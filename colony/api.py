"""
REST API (Django REST Framework).

Thin on purpose: views authorize and parse input, then call colony.services.
They never mutate colony state themselves. Add-ons can register more routes from
their AppConfig.ready(): viewsets on `router`, other views by appending a path()
to `addon_urls`.
"""

from __future__ import annotations

from datetime import date, timedelta

import logging

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.signals import user_login_failed
from django.dispatch import receiver
from django.db import IntegrityError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.views import exception_handler as drf_exception_handler

from colony_core import genetics

from . import serializers as s
from . import services
from .census import cage_census, colony_snapshot
from . import calendar
from .overview import overview
from .models import (Allele, Cage, Event, Genotype, Lab, Litter, Locus, Mating, Membership, Mouse, Protocol, Strain,
                     Task)
from .permissions import LabRole, has_role, resolve_lab
from .services import ColonyError

NO_DELETE = ["get", "post", "patch", "head", "options"]


def exception_handler(exc, context):
    """Workflow violations become 400s and database conflicts 409s, with readable messages."""
    if isinstance(exc, ColonyError):
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, IntegrityError):   # includes ProtectedError (deleting something in use)
        return Response({"detail": f"conflicts with existing records: {exc}"}, status=status.HTTP_409_CONFLICT)
    return drf_exception_handler(exc, context)


def _date(value) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ValidationError({"date": f"expected YYYY-MM-DD, got {value!r}"}) from None


class LabScoped:
    """Mixin: limit querysets to the user's labs and resolve the lab for writes."""
    permission_classes = [IsAuthenticated, LabRole]
    lab_path = "lab"          # ORM path from the model to its Lab
    write_role = "member"

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_superuser:
            qs = qs.filter(**{f"{self.lab_path}__memberships__user": user})
        lab = self.request.query_params.get("lab")
        if lab:
            if not lab.isdigit():
                raise ValidationError({"lab": "lab must be a numeric id"})
            qs = qs.filter(**{self.lab_path: lab})
        if not qs.ordered:  # stable pagination: unordered pages can skip or repeat rows
            qs = qs.order_by("pk")
        return qs

    def lab_of(self, obj) -> Lab:
        for part in self.lab_path.split("__"):
            obj = getattr(obj, part)
        return obj

    def request_lab(self, minimum: str | None = None) -> Lab:
        return resolve_lab(self.request, minimum or self.write_role)


# ── reference data (managers) ───────────────────────────────────────────────

class StrainViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = Strain.objects.prefetch_related("loci")
    serializer_class = s.StrainSerializer
    write_role = "manager"

    def perform_create(self, serializer):
        lab = self.request_lab()
        if any(locus.lab_id != lab.pk for locus in serializer.validated_data.get("loci", [])):
            raise ValidationError({"loci": "loci must belong to the same lab"})
        serializer.save(lab=lab)

    def perform_update(self, serializer):
        strain = serializer.instance
        if any(locus.lab_id != strain.lab_id for locus in serializer.validated_data.get("loci", [])):
            raise ValidationError({"loci": "loci must belong to the same lab"})
        serializer.save()


class LocusViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = Locus.objects.prefetch_related("alleles")
    serializer_class = s.LocusSerializer
    write_role = "manager"

    def perform_create(self, serializer):
        serializer.save(lab=self.request_lab())

    def perform_update(self, serializer):
        locus, d = serializer.instance, serializer.validated_data
        if "inheritance" in d and d["inheritance"] != locus.inheritance and locus.genotypes.exists():
            raise ValidationError({"inheritance": "this locus already has genotypes recorded under the current "
                                                  "inheritance; changing it would make them invalid"})
        serializer.save()


def _resolved_genotypes(locus: Locus) -> bool:
    return locus.genotypes.exclude(status=Genotype.Status.PENDING).exists()


class AlleleViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = Allele.objects.select_related("locus")
    serializer_class = s.AlleleSerializer
    lab_path = "locus__lab"
    write_role = "manager"

    def perform_create(self, serializer):
        locus = serializer.validated_data["locus"]
        if not has_role(self.request.user, locus.lab, self.write_role):
            raise PermissionDenied("you need the manager role in that locus's lab")
        serializer.save()

    def perform_update(self, serializer):
        allele, d = serializer.instance, serializer.validated_data
        if "locus" in d and d["locus"].pk != allele.locus_id:
            raise ValidationError({"locus": "an allele can't move to another locus; define a new allele instead"})
        if "symbol" in d and d["symbol"] != allele.symbol and _resolved_genotypes(allele.locus):
            raise ValidationError({"symbol": f"genotypes at {allele.locus} are stored with this symbol; "
                                             "renaming it would leave them pointing at an undefined allele"})
        serializer.save()

    def perform_destroy(self, instance):
        if _resolved_genotypes(instance.locus):
            raise ValidationError({"detail": f"genotypes at {instance.locus} may use allele {instance.symbol}; "
                                             "it can't be deleted"})
        instance.delete()


class ProtocolViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = Protocol.objects.all()
    serializer_class = s.ProtocolSerializer
    write_role = "manager"

    def perform_create(self, serializer):
        serializer.save(lab=self.request_lab())


# ── colony records and workflows (members) ──────────────────────────────────

class CageViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = Cage.objects.select_related("rack__room", "protocol", "lab")
    serializer_class = s.CageSerializer
    http_method_names = NO_DELETE

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("barcode"):
            qs = qs.filter(barcode=params["barcode"])
        return qs

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = services.create_cage(
            self.request_lab(), kind=d.get("kind", Cage.Kind.HOLDING), barcode=d.get("barcode", ""),
            rack=d.get("rack"), position=d.get("position", ""), protocol=d.get("protocol"),
            cost_center=d.get("cost_center", ""), opened_on=d.get("opened_on"), extra=d.get("extra"),
            actor=self.request.user)

    def perform_update(self, serializer):
        cage, d = serializer.instance, serializer.validated_data
        services.ensure_same_lab(cage.lab, protocol=d.get("protocol"))
        overrides = {"extra": services.clean_extra(cage.lab, "cage", d["extra"])} if "extra" in d else {}
        serializer.save(**overrides)
        services.log_edit(cage.lab, self.request.user, cage=cage, fields=sorted(d))

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        cage = services.close_cage(self.get_object(), on=_date(request.data.get("on")), actor=request.user)
        return Response(s.CageSerializer(cage).data)


class MouseViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = Mouse.objects.select_related("strain", "cage", "sire", "dam").prefetch_related("genotypes__locus")
    serializer_class = s.MouseSerializer
    http_method_names = NO_DELETE

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("cage"):
            qs = qs.filter(cage__barcode=params["cage"])
        if params.get("q"):
            qs = qs.filter(uid__icontains=params["q"])
        return qs

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = services.add_mouse(
            self.request_lab(), sex=d.get("sex", Mouse.Sex.UNKNOWN), dob=d.get("dob"), strain=d.get("strain"),
            generation=d.get("generation", ""), cage=d.get("cage"), genotypes=d.get("initial_genotypes"),
            origin=d.get("origin", Mouse.Origin.VENDOR), source=d.get("source", ""), ear_tag=d.get("ear_tag", ""),
            protocol=d.get("protocol"), uid=d.get("uid", ""), extra=d.get("extra"), actor=self.request.user)

    def perform_update(self, serializer):
        mouse, d = serializer.instance, serializer.validated_data
        if "cage" in d and d["cage"] != mouse.cage:
            raise ValidationError({"cage": "use POST /api/mice/{id}/move/ to move a mouse"})
        if "sex" in d and d["sex"] != mouse.sex and (
                mouse.genotypes.exclude(status=Genotype.Status.PENDING).exists()
                or mouse.mating_memberships.exists() or mouse.sired.exists() or mouse.mothered.exists()):
            raise ValidationError({"sex": f"{mouse} has genotypes, matings, or offspring that depend on its sex; "
                                          "ask a colony manager to correct it"})
        if "dob" in d and d["dob"] != mouse.dob and mouse.litter_id:
            raise ValidationError({"dob": f"{mouse}'s date of birth comes from litter {mouse.litter}; "
                                          "correct the litter instead"})
        services.ensure_same_lab(mouse.lab, strain=d.get("strain"), protocol=d.get("protocol"))
        if d.pop("initial_genotypes", None):
            raise ValidationError({"initial_genotypes": "use POST /api/mice/{id}/genotype/"})
        overrides = {"extra": services.clean_extra(mouse.lab, "mouse", d["extra"])} if "extra" in d else {}
        serializer.save(**overrides)
        services.log_edit(mouse.lab, self.request.user, mouse=mouse, fields=sorted(d))

    def _fresh(self, mouse: Mouse):
        """Re-read after a workflow so the response doesn't show prefetched, stale genotypes."""
        return Response(s.MouseSerializer(self.queryset.get(pk=mouse.pk)).data)

    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        mouse = self.get_object()
        cage = get_object_or_404(Cage, lab=mouse.lab, barcode=request.data.get("cage", ""))
        services.move_mouse(mouse, cage, on=_date(request.data.get("on")), actor=request.user)
        return self._fresh(mouse)

    @action(detail=True, methods=["post"], url_path="exit")
    def record_exit(self, request, pk=None):
        body = s.ExitIn(data=request.data)
        body.is_valid(raise_exception=True)
        mouse = services.record_exit(self.get_object(), actor=request.user, **body.validated_data)
        return self._fresh(mouse)

    @action(detail=True, methods=["post"])
    def genotype(self, request, pk=None):
        body = s.GenotypeIn(data=request.data)
        body.is_valid(raise_exception=True)
        d, mouse = body.validated_data, self.get_object()
        services.record_genotype(mouse, d["locus"], d["value"], method=d["method"], sample_id=d["sample_id"],
                                 assayed_on=d.get("assayed_on"), actor=request.user)
        return self._fresh(mouse)

    @action(detail=True, methods=["get"])
    def pedigree(self, request, pk=None):
        depth = request.query_params.get("depth", "4")
        if not depth.isdigit():
            raise ValidationError({"depth": "must be a whole number"})
        return Response(services.pedigree(self.get_object(), depth=min(int(depth), 8)))

    @action(detail=True, methods=["get"])
    def timeline(self, request, pk=None):
        events = Event.objects.filter(mouse=self.get_object()).select_related("actor", "mouse", "cage")[:500]
        return Response(s.EventSerializer(events, many=True).data)


class MatingViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = Mating.objects.select_related("cage", "strain_produced").prefetch_related("members__mouse")
    serializer_class = s.MatingSerializer
    http_method_names = NO_DELETE

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("cage"):
            qs = qs.filter(cage__barcode=params["cage"])
        return qs

    def create(self, request, *args, **kwargs):
        body = s.MatingIn(data=request.data)
        body.is_valid(raise_exception=True)
        d = body.validated_data
        lab = self.request_lab()
        mice = Mouse.objects.filter(lab=lab)
        cage = get_object_or_404(Cage, lab=lab, barcode=d["cage"]) if d.get("cage") else None
        mating = services.setup_mating(
            lab, sire=get_object_or_404(mice, uid=d["sire"]) if d.get("sire") else None,
            dams=[get_object_or_404(mice, uid=uid) for uid in d["dams"]], cage=cage,
            setup_date=d.get("setup_date"), kind=d.get("kind"), strain_produced=d.get("strain_produced"),
            purpose=d["purpose"], actor=request.user)
        return Response(s.MatingSerializer(mating).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def litters(self, request, pk=None):
        mating = self.get_object()
        body = s.LitterIn(data=request.data)
        body.is_valid(raise_exception=True)
        d = body.validated_data
        dam = get_object_or_404(Mouse, lab=mating.lab, uid=d["dam"]) if d.get("dam") else None
        litter = services.record_litter(mating, birth_date=d["birth_date"], born_total=d["born_total"],
                                        born_alive=d.get("born_alive"), dam=dam, actor=request.user)
        return Response(s.LitterSerializer(litter).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="add-sire")
    def add_sire(self, request, pk=None):
        mating = self.get_object()
        body = s.AddSireIn(data=request.data)
        body.is_valid(raise_exception=True)
        sire = get_object_or_404(Mouse, lab=mating.lab, uid=body.validated_data["sire"])
        mating = services.add_sire(mating, sire, on=body.validated_data.get("on"), actor=request.user)
        return Response(s.MatingSerializer(mating).data)

    @action(detail=True, methods=["post"], url_path="remove-sire")
    def remove_sire(self, request, pk=None):
        mating = self.get_object()
        body = s.RemoveSireIn(data=request.data)
        body.is_valid(raise_exception=True)
        d = body.validated_data
        to_cage = get_object_or_404(Cage, lab=mating.lab, barcode=d["to_cage"]) if d.get("to_cage") else None
        services.remove_sire(mating, on=d.get("on"), to_cage=to_cage, actor=request.user)
        mating.refresh_from_db()
        return Response(s.MatingSerializer(mating).data)

    @action(detail=True, methods=["post"])
    def end(self, request, pk=None):
        mating = services.end_mating(self.get_object(), on=_date(request.data.get("on")), actor=request.user)
        return Response(s.MatingSerializer(mating).data)

    @action(detail=True, methods=["get"])
    def prediction(self, request, pk=None):
        result, notes = services.predict_offspring(self.get_object())
        return Response({"outcomes": result.table() if result else [], "notes": notes})


class LitterViewSet(LabScoped, viewsets.ReadOnlyModelViewSet):
    queryset = Litter.objects.select_related("mating__cage", "dam", "sire")
    serializer_class = s.LitterSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("cage"):
            # A dam moved out to deliver keeps her litter with her, so match her cage too.
            barcode = params["cage"]
            qs = qs.filter(Q(mating__cage__barcode=barcode) | Q(dam__cage__barcode=barcode)).distinct()
        return qs

    @action(detail=True, methods=["post"])
    def wean(self, request, pk=None):
        body = s.WeanIn(data=request.data)
        body.is_valid(raise_exception=True)
        pups = services.wean_litter(self.get_object(), actor=request.user, **body.validated_data)
        return Response(s.MouseSerializer(pups, many=True).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def lost(self, request, pk=None):
        litter = services.mark_litter_lost(self.get_object(), on=_date(request.data.get("on")),
                                           reason=str(request.data.get("reason", "")), actor=request.user)
        return Response(s.LitterSerializer(litter).data)


class TaskViewSet(LabScoped, viewsets.ReadOnlyModelViewSet):
    queryset = Task.objects.select_related("cage", "mouse", "assigned_to")
    serializer_class = s.TaskSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        state = params.get("status", Task.Status.OPEN)
        if state != "all":
            qs = qs.filter(status=state)
        if params.get("cage"):
            qs = qs.filter(cage__barcode=params["cage"])
        if params.get("assigned_to") == "me":
            qs = qs.filter(assigned_to=self.request.user)
        elif params.get("assigned_to") == "nobody":
            qs = qs.filter(assigned_to__isnull=True)
        elif params.get("assigned_to"):
            qs = qs.filter(assigned_to__username=params["assigned_to"])
        return qs

    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        """POST {"to": "username"} to hand a task over, or {"to": null} to put it back."""
        self.request_lab("member")
        task = self.get_object()
        username = request.data.get("to")
        user = None
        if username:
            user = get_user_model().objects.filter(username=username).first()
            if user is None:
                raise ValidationError({"to": f"no user called {username}"})
        return Response(s.TaskSerializer(services.assign_task(task, user, actor=request.user)).data)

    @action(detail=False, methods=["get"])
    def people(self, request):
        """Who can be given work in this workspace, so the picker cannot offer an outsider."""
        lab = self.request_lab("viewer")
        rows = (Membership.objects.filter(lab=lab).select_related("user")
                .order_by("user__username"))
        return Response([{"username": m.user.get_username(), "role": m.role} for m in rows])

    @action(detail=True, methods=["post"])
    def done(self, request, pk=None):
        return Response(s.TaskSerializer(services.complete_task(self.get_object(), actor=request.user)).data)

    @action(detail=True, methods=["post"])
    def dismiss(self, request, pk=None):
        days = str(request.data.get("snooze_days", 7))
        if not days.isdigit():
            raise ValidationError({"snooze_days": "must be a whole number"})
        task = services.dismiss_task(self.get_object(), snooze_days=int(days), actor=request.user)
        return Response(s.TaskSerializer(task).data)


class EventViewSet(LabScoped, viewsets.ReadOnlyModelViewSet):
    queryset = Event.objects.select_related("actor", "mouse", "cage")
    serializer_class = s.EventSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        kind = self.request.query_params.get("kind")
        return qs.filter(kind=kind) if kind else qs


# ── planning and reports ────────────────────────────────────────────────────

class PlannerView(APIView):
    """POST a proposed cross; get offspring probabilities and the litters needed for a cohort."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        body = s.PlannerIn(data=request.data)
        body.is_valid(raise_exception=True)
        d = body.validated_data
        lab = resolve_lab(request, "viewer")
        loci = {locus.symbol: locus for locus in Locus.objects.filter(lab=lab, symbol__in=d["loci"])}
        missing = [symbol for symbol in d["loci"] if symbol not in loci]
        if missing:
            raise ValidationError({"loci": f"not defined in this lab: {', '.join(missing)}"})
        try:
            result = genetics.cross([loci[symbol].as_core() for symbol in d["loci"]], d["sire"], d["dam"])
            wants_target = bool(d["target"]) or d["target_sex"] is not None
            p = result.probability(d["target"], sex=d["target_sex"]) if wants_target else None
        except (genetics.GenotypeError, KeyError, ValueError) as exc:
            raise ValidationError({"detail": str(exc)}) from None
        answer = {"outcomes": result.table(), "warnings": result.warnings}
        if p is not None:
            answer["p_target"] = {"fraction": str(p), "percent": round(float(p) * 100, 2)}
            if d["animals_needed"] and p > 0:
                weaned = d.get("weaned_per_litter") or lab.policy.weaned_per_litter
                answer["litters_needed"] = genetics.litters_needed(float(p), d["animals_needed"], weaned,
                                                                   d["confidence"])
        return Response(answer)


class CalendarView(APIView):
    """GET ?from=YYYY-MM-DD&to=YYYY-MM-DD — the colony's dates, derived from the records."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        lab = resolve_lab(request, "viewer")
        today = timezone.localdate()
        start = _date(request.query_params.get("from")) or today.replace(day=1)
        end = _date(request.query_params.get("to")) or (start + timedelta(days=41))
        try:
            rows = calendar.entries(lab, start, end)
        except ValueError as exc:
            raise ValidationError({"to": str(exc)})
        return Response({"from": start.isoformat(), "to": end.isoformat(), "entries": rows,
                         "due_soon": calendar.due_soon(lab, today)})


class OverviewView(APIView):
    """GET /api/overview/ — the dashboard in one request. Read-only."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        lab = resolve_lab(request, "viewer")
        return Response(overview(lab, timezone.localdate()))


class CensusView(APIView):
    """GET ?start=YYYY-MM-DD&end=YYYY-MM-DD (default: month to date)."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        lab = resolve_lab(request, "viewer")
        today = timezone.localdate()
        start = _date(request.query_params.get("start")) or today.replace(day=1)
        end = _date(request.query_params.get("end")) or today
        if end < start:
            raise ValidationError({"end": "end is before start"})
        return Response({"census": cage_census(lab, start, end), "snapshot": colony_snapshot(lab)})


# ── session (for the web frontend) ──────────────────────────────────────────

def _lab_state(lab, role: str) -> dict:
    """One workspace, as the browser needs it: who you are in it, and what lives in it."""
    return {"id": lab.pk, "name": lab.name, "role": role, "species": lab.species,
            "species_info": lab.species_info.as_dict()}


def _session_state(request) -> dict:
    user = request.user
    if not user.is_authenticated:
        return {"authenticated": False}
    if user.is_superuser:
        labs = [_lab_state(lab, "admin") for lab in Lab.objects.order_by("name")]
    else:
        labs = [_lab_state(m.lab, m.role)
                for m in Membership.objects.filter(user=user).select_related("lab").order_by("lab__name")]
    return {"authenticated": True, "username": user.get_username(), "labs": labs}


@method_decorator(ensure_csrf_cookie, name="dispatch")
class SessionView(APIView):
    """GET: who is signed in and their labs; also sets the CSRF cookie the frontend sends back."""
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(_session_state(request))


auth_log = logging.getLogger("colony.auth")


@receiver(user_login_failed)
def _log_failed_login(sender, credentials, request=None, **kwargs):
    """Leave a trace of password guessing. Never log the password."""
    ip = request.META.get("REMOTE_ADDR", "?") if request is not None else "?"
    auth_log.warning("failed login for %r from %s", str(credentials.get("username", ""))[:150], ip)


@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    """POST {username, password}. CSRF is enforced even though the caller isn't signed in yet;
    attempts are rate-limited per client IP (REST_FRAMEWORK DEFAULT_THROTTLE_RATES["login"])."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        user = authenticate(request, username=str(request.data.get("username", "")),
                            password=str(request.data.get("password", "")))
        if user is None or not user.is_active:
            return Response({"detail": "Wrong username or password."}, status=status.HTTP_400_BAD_REQUEST)
        login(request, user)
        return Response(_session_state(request))


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response({"authenticated": False})


router = DefaultRouter()

# Add-ons append path() entries here from AppConfig.ready() for views the router can't carry.
# config/urls.py includes them under /api/.
addon_urls: list = []

router.register("strains", StrainViewSet)
router.register("loci", LocusViewSet)
router.register("alleles", AlleleViewSet)
router.register("protocols", ProtocolViewSet)
router.register("cages", CageViewSet)
router.register("mice", MouseViewSet)
router.register("matings", MatingViewSet)
router.register("litters", LitterViewSet)
router.register("tasks", TaskViewSet)
router.register("events", EventViewSet)

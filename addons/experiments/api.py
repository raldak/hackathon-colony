"""
/api/experiments/ : studies, cohorts, dosing, and samples.

  GET/POST  /api/experiments/                      list and create studies
  GET       /api/experiments/{id}/                 one study with groups and timepoints
  POST      /api/experiments/{id}/candidates/      who could be used, and why others can't
  POST      /api/experiments/{id}/plan-cohort/     propose a split (writes nothing)
  POST      /api/experiments/{id}/commit-cohort/   write a confirmed split
  POST      /api/experiments/{id}/assign/          add one animal
  POST      /api/experiments/{id}/start/           draft -> running
  POST      /api/experiments/{id}/close/           finish or abandon
  GET       /api/assignments/                      animals on study
  POST      /api/assignments/{id}/dose/            record a dose given
  POST      /api/assignments/{id}/exclude/         drop an animal, with a reason
  GET       /api/assignments/{id}/schedule/        when each timepoint falls for this animal
  GET/POST  /api/samples/ , /api/samples/collect/  samples
  POST      /api/samples/{id}/store/ , /use/       put in a box, or use up
  GET       /api/samples/tissues/                  the tissue list the collection dialog shows
  POST      /api/samples/{id}/histology/           send a sample to histology
  GET       /api/histology/                        what is in fixative, in a block, or on a slide
  POST      /api/histology/{id}/advance/           move a prep to its next stage
  GET       /api/experiments/measures/             the measures the entry grid offers
  GET       /api/experiments/{id}/series/          one measure, summarized by group, for a chart
  GET       /api/experiments/{id}/measured/        which measures this study holds
  POST      /api/experiments/{id}/measurements/    record a screen's worth of readings
  GET/POST  /api/assay-sessions/                   GTTs, ITTs and other challenge runs
  GET       /api/assay-sessions/{id}/series/       one session's curves, with the area under them

Every write goes through addons.experiments.services or .cohort, never through a serializer's
save(), so the study invariants and the event trail always apply.
"""

from __future__ import annotations

from django.db.models import ProtectedError, Q
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from colony.api import LabScoped, router
from colony.models import Lab, Mouse

from . import cohort as cohort_builder
from . import services
from . import arrive as arrive_report
from . import measures as measure_catalogue
from . import tissues as tissue_catalogue
from .models import (Assignment, AssaySession, Box, CollectionSchema, Experiment, Freezer, Group,
                     HistologyPrep, Rack, Sample, Timepoint)
from .serializers import (AssignIn, AssignmentSerializer, BoxSerializer, CohortSearchIn, CollectIn,
                          CollectBatchIn, CollectionSchemaSerializer, DoseIn, DoseSerializer, ExcludeIn,
                          ExperimentSerializer, FreezerSerializer,
                          AssaySessionIn, AssaySessionSerializer, GroupSerializer, HistologyIn,
                          HistologySerializer, HistologyStageIn, MeasurementSerializer,
                          MeasurementsIn, RackSerializer, SampleSerializer, StoreIn,
                          TimepointSerializer, UseIn)


def _checked(form_class, request):
    form = form_class(data=request.data)
    form.is_valid(raise_exception=True)
    return form.validated_data


def _study_error(exc) -> Response:
    """A broken study rule is the user's problem to fix, not a server fault."""
    return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class ExperimentViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = (Experiment.objects.select_related("lab", "protocol")
                .prefetch_related("groups", "timepoints"))
    serializer_class = ExperimentSerializer
    write_role = "member"

    def perform_create(self, serializer):
        serializer.save(lab=self.request_lab(), lead=self.request.user)

    @action(detail=True, methods=["post"])
    def candidates(self, request, pk=None):
        """Who could go on this study, and for everyone else, why not."""
        experiment = self.get_object()
        wanted = _checked(CohortSearchIn, request)
        found = cohort_builder.find_candidates(
            experiment, strain=wanted.get("strain"), sex=wanted.get("sex", ""),
            min_age_days=wanted.get("min_age_days"), max_age_days=wanted.get("max_age_days"),
            genotype=wanted.get("genotype"))
        return Response({"candidates": [c.as_dict() for c in found],
                         "eligible": sum(1 for c in found if c.eligible)})

    @action(detail=True, methods=["post"], url_path="plan-cohort")
    def plan_cohort(self, request, pk=None):
        """Propose a split. Writes nothing: a person confirms it (CLAUDE.md rule 9)."""
        experiment = self.get_object()
        wanted = _checked(CohortSearchIn, request)
        seed = wanted.get("seed") or ""
        if not seed:
            return Response({"detail": "choose a seed, so the split can be reproduced later"},
                            status=status.HTTP_400_BAD_REQUEST)
        found = cohort_builder.find_candidates(
            experiment, strain=wanted.get("strain"), sex=wanted.get("sex", ""),
            min_age_days=wanted.get("min_age_days"), max_age_days=wanted.get("max_age_days"),
            genotype=wanted.get("genotype"))
        try:
            plan = cohort_builder.plan_cohort(
                experiment, found, seed=seed, balance_by=tuple(wanted.get("balance_by") or ()),
                per_group=wanted.get("per_group"), by_weight=wanted.get("by_weight", False))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(plan)

    @action(detail=True, methods=["post"], url_path="commit-cohort")
    def commit_cohort(self, request, pk=None):
        """Write a split the person has looked at and accepted."""
        experiment = self.get_object()
        self.request_lab("member")
        try:
            created = cohort_builder.commit_cohort(experiment, request.data, actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response({"assigned": len(created),
                         "experiment": ExperimentSerializer(experiment).data},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        experiment = self.get_object()
        wanted = _checked(AssignIn, request)
        group = experiment.groups.filter(pk=wanted["group"]).first()
        mouse = Mouse.objects.filter(pk=wanted["mouse"], lab=experiment.lab).first()
        if group is None or mouse is None:
            return Response({"detail": "unknown group or animal"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            assignment = services.assign_mouse(
                experiment, group, mouse, actor=request.user,
                animal_label=wanted.get("animal_label", ""),
                baseline_weight_g=wanted.get("baseline_weight_g"))
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(AssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        try:
            experiment = services.start_experiment(self.get_object(), actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(ExperimentSerializer(experiment).data)

    @action(detail=True, methods=["post"], url_path="close")
    def close_study(self, request, pk=None):
        wanted = str(request.data.get("status") or Experiment.Status.COMPLETE)
        try:
            experiment = services.close_experiment(self.get_object(), status=wanted,
                                                   actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(ExperimentSerializer(experiment).data)

    # ---- measurements -----------------------------------------------------

    @action(detail=False, methods=["get"])
    def measures(self, request):
        """The catalogue the entry grid offers. Static, so it needs no study and no database."""
        self.request_lab("viewer")
        return Response({"groups": measure_catalogue.groups(),
                         "curve_minutes": measure_catalogue.DEFAULT_CURVE_MINUTES})

    @action(detail=True, methods=["get"])
    def arrive(self, request, pk=None):
        """The ARRIVE essential items this study can answer, and the ones it cannot.

        Read-only and deterministic: the same study gives the same words every time, because
        the words are assembled from rows rather than generated.
        """
        return Response(arrive_report.report(self.get_object()))

    @action(detail=True, methods=["get"])
    def measured(self, request, pk=None):
        """Which measures this study actually holds, so the picker offers only live ones."""
        return Response({"measured": services.measured_in(self.get_object())})

    @action(detail=True, methods=["get"])
    def series(self, request, pk=None):
        experiment = self.get_object()
        measure = request.query_params.get("measure", "")
        if not measure:
            return Response({"detail": "say which measure"}, status=status.HTTP_400_BAD_REQUEST)
        session = None
        if request.query_params.get("session"):
            session = experiment.assay_sessions.filter(
                pk=request.query_params["session"]).first()
            if session is None:
                return Response({"detail": "unknown session"},
                                status=status.HTTP_400_BAD_REQUEST)
        return Response(services.series(experiment, measure, session=session))

    @action(detail=True, methods=["post"])
    def measurements(self, request, pk=None):
        experiment = self.get_object()
        self.request_lab("member")
        wanted = _checked(MeasurementsIn, request)
        session = None
        if wanted.get("session"):
            session = experiment.assay_sessions.filter(pk=wanted["session"]).first()
            if session is None:
                return Response({"detail": "unknown session"},
                                status=status.HTTP_400_BAD_REQUEST)
        try:
            written = services.record_many(experiment, wanted["rows"], session=session,
                                           actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response({"recorded": len(written),
                         "measurements": MeasurementSerializer(written, many=True).data},
                        status=status.HTTP_201_CREATED)


class AssaySessionViewSet(LabScoped, viewsets.ModelViewSet):
    """GTTs, ITTs and other challenge runs.

    A session is a plan plus a date, so it is ordinary CRUD like groups and timepoints — but its
    readings are records, and deleting a session would take them with it. So a session holding
    readings cannot be removed.
    """

    queryset = (AssaySession.objects.select_related("experiment", "experiment__lab")
                .prefetch_related("measurements"))
    serializer_class = AssaySessionSerializer
    lab_path = "experiment__lab"
    write_role = "member"

    def get_queryset(self):
        qs = super().get_queryset()
        experiment = self.request.query_params.get("experiment")
        return qs.filter(experiment=experiment) if experiment else qs

    def create(self, request, *args, **kwargs):
        lab = self.request_lab("member")
        experiment = Experiment.objects.filter(pk=request.data.get("experiment"),
                                               lab=lab).first()
        if experiment is None:
            return Response({"detail": "unknown study"}, status=status.HTTP_400_BAD_REQUEST)
        wanted = _checked(AssaySessionIn, request)
        session = AssaySession.objects.create(experiment=experiment, **wanted)
        return Response(AssaySessionSerializer(session).data, status=status.HTTP_201_CREATED)

    def destroy(self, request, *args, **kwargs):
        session = self.get_object()
        if session.measurements.exists():
            return Response(
                {"detail": f"{session} holds readings, so removing it would delete them. "
                           f"Leave it, or clear its readings first."},
                status=status.HTTP_400_BAD_REQUEST)
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["get"])
    def series(self, request, pk=None):
        session = self.get_object()
        measure = request.query_params.get("measure", "glucose")
        return Response(services.series(session.experiment, measure, session=session))


class StudyDesignViewSet(LabScoped, viewsets.ModelViewSet):
    """Groups and timepoints: the study's design, edited directly.

    Unlike assignments and doses, these are a plan rather than a record of what happened to an
    animal, so they are ordinary CRUD. What they must not do is rewrite history: a group that
    animals are assigned to can be edited but not deleted, or those animals would lose the arm
    they were in.
    """

    lab_path = "experiment__lab"

    def get_queryset(self):
        qs = super().get_queryset()
        experiment = self.request.query_params.get("experiment")
        if experiment:
            qs = qs.filter(experiment=experiment)
        return qs

    def perform_create(self, serializer):
        lab = self.request_lab()
        experiment = Experiment.objects.filter(pk=self.request.data.get("experiment"),
                                               lab=lab).first()
        if experiment is None:
            raise ValidationError({"experiment": "unknown study in this lab"})
        serializer.save(experiment=experiment)

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {"detail": "animals are assigned to this, so it can't be removed. "
                           "Edit it instead, or drop the animals first."},
                status=status.HTTP_400_BAD_REQUEST)


class GroupViewSet(StudyDesignViewSet):
    queryset = Group.objects.select_related("experiment", "experiment__lab")
    serializer_class = GroupSerializer


class TimepointViewSet(StudyDesignViewSet):
    queryset = Timepoint.objects.select_related("experiment", "experiment__lab")
    serializer_class = TimepointSerializer


class AssignmentViewSet(LabScoped, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                        viewsets.GenericViewSet):
    queryset = (Assignment.objects.select_related("experiment", "group", "mouse", "mouse__cage")
                .prefetch_related("doses"))
    serializer_class = AssignmentSerializer
    lab_path = "experiment__lab"

    def get_queryset(self):
        qs = super().get_queryset()
        experiment = self.request.query_params.get("experiment")
        if experiment:
            qs = qs.filter(experiment=experiment)
        return qs

    @action(detail=True, methods=["post"])
    def dose(self, request, pk=None):
        """Record a dose actually given. Timepoints for this animal count from this moment."""
        assignment = self.get_object()
        wanted = _checked(DoseIn, request)
        try:
            given = services.record_dose(
                assignment, given_at=wanted.get("given_at"), amount=wanted.get("amount"),
                units=wanted.get("units", ""), route=wanted.get("route", ""),
                volume_ml=wanted.get("volume_ml"), body_weight_g=wanted.get("body_weight_g"),
                actor=request.user, notes=wanted.get("notes", ""))
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(DoseSerializer(given).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def exclude(self, request, pk=None):
        wanted = _checked(ExcludeIn, request)
        try:
            assignment = services.exclude_mouse(self.get_object(), wanted["reason"],
                                                on=wanted.get("on"), actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(AssignmentSerializer(assignment).data)

    @action(detail=True, methods=["get"])
    def schedule(self, request, pk=None):
        """When each timepoint falls for this animal, from the dose it was actually given."""
        return Response({"schedule": services.collection_schedule(self.get_object())})


class SampleViewSet(LabScoped, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                    viewsets.GenericViewSet):
    queryset = (Sample.objects.select_related("mouse", "timepoint", "dose", "box", "box__rack",
                                              "box__rack__freezer"))
    serializer_class = SampleSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        for field in ("assignment", "mouse", "tissue", "status"):
            value = self.request.query_params.get(field)
            if value:
                qs = qs.filter(**{field: value})
        return qs

    @action(detail=False, methods=["post"])
    def collect(self, request):
        lab = self.request_lab("member")
        wanted = _checked(CollectIn, request)
        mouse = Mouse.objects.filter(pk=wanted["mouse"], lab=lab).first()
        if mouse is None:
            return Response({"detail": "unknown animal"}, status=status.HTTP_400_BAD_REQUEST)
        assignment = timepoint = None
        if wanted.get("assignment"):
            assignment = Assignment.objects.filter(pk=wanted["assignment"],
                                                   experiment__lab=lab).first()
            if assignment is None:
                return Response({"detail": "unknown assignment"}, status=status.HTTP_400_BAD_REQUEST)
            if wanted.get("timepoint"):
                timepoint = assignment.experiment.timepoints.filter(pk=wanted["timepoint"]).first()
                if timepoint is None:
                    return Response({"detail": "unknown timepoint"},
                                    status=status.HTTP_400_BAD_REQUEST)
        try:
            sample = services.collect_sample(
                mouse, wanted["tissue"], uid=wanted["uid"], assignment=assignment,
                timepoint=timepoint, collected_at=wanted.get("collected_at"),
                preservation=wanted["preservation"], amount=wanted.get("amount"),
                amount_units=wanted.get("amount_units", ""), barcode=wanted.get("barcode", ""),
                actor=request.user, notes=wanted.get("notes", ""))
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(SampleSerializer(sample).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="collect-batch")
    def collect_batch(self, request):
        """Take one schema's worth of tissues from a whole cage at once.

        The animals are resolved here rather than trusted from the client, so an ID from another
        workspace cannot slip in with the rest of a cage.
        """
        lab = self.request_lab("member")
        wanted = _checked(CollectBatchIn, request)
        mice = list(Mouse.objects.filter(pk__in=wanted["mice"], lab=lab))
        missing = set(wanted["mice"]) - {mouse.pk for mouse in mice}
        if missing:
            return Response({"mice": f"not in this workspace: {sorted(missing)}"},
                            status=status.HTTP_400_BAD_REQUEST)
        # Keep the order the client sent, so the printed labels follow the order of the rack.
        order = {pk: index for index, pk in enumerate(wanted["mice"])}
        mice.sort(key=lambda mouse: order[mouse.pk])

        items = wanted.get("items")
        if wanted.get("schema"):
            schema = CollectionSchema.objects.filter(pk=wanted["schema"], lab=lab).first()
            if schema is None:
                return Response({"schema": "unknown schema"}, status=status.HTTP_400_BAD_REQUEST)
            items = schema.items
        try:
            made = services.collect_batch(lab, mice, items, collected_at=wanted.get("collected_at"),
                                          actor=request.user, notes=wanted.get("notes", ""))
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(SampleSerializer(made, many=True).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"])
    def tissues(self, request):
        """The clickable list. Static, so it needs no lab and no database.

        It also comes back with what this lab has typed before, so a tissue somebody added once is
        one tap for everyone else the next time instead of being retyped and misspelled.
        """
        lab = self.request_lab("viewer")
        seen = (Sample.objects.filter(lab=lab).values_list("tissue", flat=True)
                .distinct().order_by("tissue"))
        extra = sorted({t for t in seen if t and t not in tissue_catalogue.KNOWN})
        return Response({"groups": tissue_catalogue.groups(), "used_here": extra})

    @action(detail=True, methods=["post"])
    def histology(self, request, pk=None):
        sample = self.get_object()
        self.request_lab("member")
        wanted = _checked(HistologyIn, request)
        try:
            prep = services.prep_for_histology(
                sample, fixative=wanted["fixative"], fixative_other=wanted["fixative_other"],
                into_fixative_at=wanted.get("into_fixative_at"), medium=wanted["medium"],
                cassette=wanted["cassette"], orientation=wanted["orientation"],
                stains=wanted["stains"], notes=wanted["notes"], actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(HistologySerializer(prep).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def store(self, request, pk=None):
        sample = self.get_object()
        wanted = _checked(StoreIn, request)
        box = Box.objects.filter(Q(rack__freezer__lab=sample.lab)
                                 | Q(rack__freezer__shared_with=sample.lab),
                                 pk=wanted["box"]).first()
        if box is None:
            return Response({"detail": "unknown box"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            sample = services.store_sample(sample, box, wanted["position"], actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(SampleSerializer(sample).data)

    @action(detail=True, methods=["post"])
    def use(self, request, pk=None):
        wanted = _checked(UseIn, request)
        try:
            sample = services.use_sample(self.get_object(), status=wanted["status"],
                                         reason=wanted.get("reason", ""), actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(SampleSerializer(sample).data)


class StorageViewSet(LabScoped, viewsets.ModelViewSet):
    """Freezers, racks and boxes. Furniture, not records: plain CRUD.

    What can't happen is losing track of a sample: anything holding one refuses to be deleted,
    with a message that says what to do instead.
    """

    shared_path = "shared_with"   # ORM path from the model to the labs it is shared with

    def get_queryset(self):
        """Visible if your workspace owns it or the owner shared it with you."""
        qs = super(LabScoped, self).get_queryset()
        user = self.request.user
        if not user.is_superuser:
            qs = qs.filter(Q(**{f"{self.lab_path}__memberships__user": user})
                           | Q(**{f"{self.shared_path}__memberships__user": user}))
        lab = self.request.query_params.get("lab")
        if lab:
            if not lab.isdigit():
                raise ValidationError({"lab": "lab must be a numeric id"})
            qs = qs.filter(Q(**{self.lab_path: lab}) | Q(**{self.shared_path: lab}))
        qs = qs.distinct()          # a freezer shared with two of your workspaces is still one row
        return qs if qs.ordered else qs.order_by("pk")

    def freezer_of(self, obj) -> Freezer:
        if isinstance(obj, Freezer):
            return obj
        return obj.freezer if isinstance(obj, Rack) else obj.rack.freezer

    def labs_of(self, obj) -> list[Lab]:
        """Reading is allowed from the owning workspace and every one it is shared with."""
        freezer = self.freezer_of(obj)
        return [freezer.lab, *freezer.shared_with.all()]

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({"detail": "this still holds samples, so it can't be removed. "
                                       "Move or use up its samples first."},
                            status=status.HTTP_400_BAD_REQUEST)


class FreezerViewSet(StorageViewSet):
    queryset = Freezer.objects.prefetch_related("racks")
    serializer_class = FreezerSerializer

    def perform_create(self, serializer):
        serializer.save(lab=self.request_lab())


class RackViewSet(StorageViewSet):
    queryset = Rack.objects.select_related("freezer")
    serializer_class = RackSerializer
    lab_path = "freezer__lab"
    shared_path = "freezer__shared_with"


class BoxViewSet(StorageViewSet):
    queryset = Box.objects.select_related("rack", "rack__freezer")
    serializer_class = BoxSerializer
    lab_path = "rack__freezer__lab"
    shared_path = "rack__freezer__shared_with"

    @action(detail=True, methods=["get"])
    def contents(self, request, pk=None):
        """What is in each square, so a box can be drawn as the grid it is."""
        box = self.get_object()
        held = {s.position: s for s in box.samples.filter(status=Sample.Status.STORED)
                .select_related("mouse", "lab")}
        squares = []
        for row in range(box.rows):
            for column in range(1, box.columns + 1):
                position = f"{chr(ord('A') + row)}{column}"
                sample = held.get(position)
                # A shared box holds samples from more than one workspace, so each square says
                # which one and which species it came from; otherwise two rows of tubes look alike.
                species = sample.lab.species_info if sample else None
                squares.append({
                    "position": position,
                    "sample": sample.pk if sample else None,
                    "uid": sample.uid if sample else None,
                    "tissue": sample.tissue if sample else None,
                    "mouse_uid": sample.mouse.uid if sample else None,
                    "workspace": sample.lab.name if sample else None,
                    "species": species.name if species else None,
                    "species_colour": species.colour if species else None,
                })
        return Response({"box": BoxSerializer(box).data, "squares": squares})


class HistologyViewSet(LabScoped, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                       viewsets.GenericViewSet):
    """The histology bench: what is in fixative, what is in a block, what is on a slide.

    Read-only except for `advance`, like every other list in the app — stages move through the
    service so each step leaves an event behind it.
    """

    queryset = (HistologyPrep.objects.select_related("sample", "sample__mouse", "sample__lab")
                .order_by("stage", "into_fixative_at"))
    serializer_class = HistologySerializer
    lab_path = "sample__lab"
    write_role = "member"

    def get_queryset(self):
        qs = super().get_queryset()
        stage = self.request.query_params.get("stage")
        if stage:
            qs = qs.filter(stage=stage)
        return qs

    @action(detail=True, methods=["post"])
    def advance(self, request, pk=None):
        prep = self.get_object()
        self.request_lab("member")
        wanted = _checked(HistologyStageIn, request)
        try:
            prep = services.advance_histology(
                prep, stage=wanted["stage"],
                out_of_fixative_at=wanted.get("out_of_fixative_at"),
                medium=wanted.get("medium") or None, block=wanted["block"],
                sections_cut=wanted.get("sections_cut"),
                section_microns=wanted.get("section_microns"),
                stains=wanted.get("stains"), notes=wanted["notes"], actor=request.user)
        except services.StudyError as exc:
            return _study_error(exc)
        return Response(HistologySerializer(prep).data)


router.register("experiments", ExperimentViewSet)
router.register("groups", GroupViewSet)
router.register("timepoints", TimepointViewSet)
router.register("assignments", AssignmentViewSet)
router.register("samples", SampleViewSet)
router.register("freezers", FreezerViewSet)
router.register("racks", RackViewSet)
router.register("boxes", BoxViewSet)
router.register("histology", HistologyViewSet)
class CollectionSchemaViewSet(LabScoped, viewsets.ModelViewSet):
    """Named sets of tissues. Editing one never reaches back into samples already collected."""
    queryset = CollectionSchema.objects.all()
    serializer_class = CollectionSchemaSerializer

    def perform_create(self, serializer):
        lab = self.request_lab("member")
        self._name_is_free(lab, serializer.validated_data.get("name", ""))
        serializer.save(lab=lab)

    def perform_update(self, serializer):
        lab = self.request_lab("member")
        name = serializer.validated_data.get("name")
        if name and name != serializer.instance.name:
            self._name_is_free(lab, name)
        serializer.save()

    @staticmethod
    def _name_is_free(lab, name):
        """A readable 400 rather than the database's 409.

        Two schemas with one name is a naming mistake someone can fix in the field they are
        looking at, not a conflict with a record they have never seen.
        """
        if CollectionSchema.objects.filter(lab=lab, name__iexact=(name or "").strip()).exists():
            raise ValidationError({"name": f"this workspace already has a schema called {name}"})

    def perform_destroy(self, instance):
        self.request_lab("manager")
        instance.delete()


router.register("collection-schemas", CollectionSchemaViewSet)
router.register("assay-sessions", AssaySessionViewSet)

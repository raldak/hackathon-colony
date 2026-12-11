"""
/api/imports/ : upload a spreadsheet, review it, then commit it.

  POST   /api/imports/              multipart: file (.xlsx or .csv), lab   -> batch + analysis
  GET    /api/imports/              this lab's imports (no analysis)
  GET    /api/imports/{id}/         batch + fresh analysis
  POST   /api/imports/{id}/decide/  one decision (see DecisionIn) -> fresh analysis
  POST   /api/imports/{id}/commit/  write it to the colony, all or nothing
  POST   /api/imports/{id}/discard/

Importing needs the manager role, and so does reading an import (it holds raw spreadsheet rows).
Nothing touches colony records until commit. Every decision and discard is an event, so the
audit trail shows who accepted which guess. The parsed rows are cleared on commit or discard.

Deployments must also cap request bodies at the proxy (about 11 MB for /api/imports/);
the size check here runs before the body is parsed, but only a proxy stops a slow upload.
"""

from __future__ import annotations

from django.db import transaction
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response

from colony.api import LabScoped, router
from colony.events import emit
from colony.models import Membership

from .analyze import PAIR_EDITABLE
from .commit import commit_batch, run_analysis
from .models import ImportBatch
from .reader import read_workbook

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_REQUEST_BYTES = MAX_UPLOAD_BYTES + 512 * 1024      # the file plus multipart overhead
MAX_TEXT, MAX_GENOTYPE = 200, 30
ALLOWED_SUFFIXES = (".xlsx", ".csv")


class BatchSerializer(serializers.ModelSerializer):
    created_by = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        model = ImportBatch
        fields = ["id", "lab", "filename", "status", "created_by", "created_at", "committed_at", "result"]
        read_only_fields = fields


class DecisionIn(serializers.Serializer):
    TYPES = ["mapping", "confirm_mapping", "locus", "confirm_locus", "row", "confirm_code", "primary_sheet",
             "close_empty_cages"]
    type = serializers.ChoiceField(choices=TYPES)
    key = serializers.CharField(required=False, max_length=300)
    value = serializers.JSONField(required=False)
    column = serializers.CharField(required=False, max_length=120)
    symbol = serializers.CharField(required=False, max_length=60)
    kind = serializers.ChoiceField(choices=["floxed", "transgene"], required=False)
    inheritance = serializers.ChoiceField(choices=["autosomal", "x_linked"], required=False)
    action = serializers.ChoiceField(choices=["confirm", "skip", "unskip", "edit"], required=False)
    edits = serializers.DictField(required=False)      # checked field by field in _clean_edits
    code = serializers.CharField(required=False, max_length=60)
    name = serializers.CharField(required=False, max_length=120)


EDITABLE = {"sex", "dob", "cage", "mom", "dad", "status", "event_date", "project", "notes", "genotypes"}


def _short_text(value, limit: int, name: str) -> str:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise ValidationError({name: "must be text"})
    text = str(value).strip()
    if len(text) > limit:
        raise ValidationError({name: f"at most {limit} characters"})
    return text


def _clean_edits(edits, analysis: dict) -> dict:
    if not isinstance(edits, dict):
        raise ValidationError({"edits": "must be an object"})
    unknown = set(edits) - EDITABLE
    if unknown:
        raise ValidationError({"edits": f"can't edit {', '.join(sorted(map(str, unknown)))}"})
    columns = {l["column"] for l in analysis.get("loci", [])}
    clean = {}
    for name, value in edits.items():
        if name == "genotypes":
            if not isinstance(value, dict) or set(value) - columns:
                raise ValidationError({"edits": "genotypes must map this file's genotype columns to values"})
            clean[name] = {k: _short_text(v, MAX_GENOTYPE, f"genotypes.{k}") for k, v in value.items()}
        else:
            clean[name] = _short_text(value, 2000 if name == "notes" else MAX_TEXT, name)
    return clean


def _clean_value(value):
    if value is None or isinstance(value, bool):
        return value
    return _short_text(value, MAX_TEXT, "value")


def _require(data: dict, *names: str) -> None:
    missing = [n for n in names if data.get(n) in (None, "")]
    if missing:
        raise ValidationError({n: "required for this decision" for n in missing})


def apply_decision(batch: ImportBatch, d: dict, analysis: dict) -> None:
    settings, decisions = dict(batch.settings), dict(batch.decisions)
    kind = d["type"]
    if "value" in d:
        d = {**d, "value": _clean_value(d["value"])}
    if kind in ("mapping", "confirm_mapping"):
        _require(d, "key")
        if d["key"] not in {m["key"] for m in analysis.get("mappings", [])}:
            raise ValidationError({"key": "no such value check"})
        if kind == "mapping":
            entry = next(m for m in analysis["mappings"] if m["key"] == d["key"])
            allowed = {o["value"] for o in entry["options"]}
            if allowed and d.get("value") not in allowed:
                raise ValidationError({"value": f"choose one of: {', '.join(sorted(map(str, allowed)))}"})
            if not allowed and not str(d.get("value") or "").strip():
                raise ValidationError({"value": "enter a value"})
            settings.setdefault("values", {})[d["key"]] = d["value"] if allowed else str(d["value"]).strip()
        settings.setdefault("confirmed_values", [])
        if d["key"] not in settings["confirmed_values"]:
            settings["confirmed_values"].append(d["key"])
    elif kind in ("locus", "confirm_locus"):
        _require(d, "column")
        if d["column"] not in {l["column"] for l in analysis.get("loci", [])}:
            raise ValidationError({"column": "no such genotype column"})
        if kind == "locus":
            _require(d, "symbol", "kind")
            settings.setdefault("loci", {})[d["column"]] = {"symbol": d["symbol"].strip(), "kind": d["kind"],
                                                            "inheritance": d.get("inheritance") or "autosomal"}
        settings.setdefault("confirmed_loci", [])
        if d["column"] not in settings["confirmed_loci"]:
            settings["confirmed_loci"].append(d["column"])
    elif kind == "row":
        _require(d, "key", "action")
        rows = {r["key"]: r for group in ("mice", "pairs", "founders") for r in analysis.get(group, [])}
        if d["key"] not in rows:
            raise ValidationError({"key": "no such row"})
        decision = dict(decisions.get(d["key"], {}))
        if d["action"] == "confirm":
            codes = {i["code"] for i in rows[d["key"]]["issues"] if i["level"] == "confirm"}
            decision["accepted"] = sorted(set(decision.get("accepted", [])) | codes)
        elif d["action"] in ("skip", "unskip"):
            decision["skip"] = d["action"] == "skip"
        else:
            if d["key"].startswith("pair:"):
                raw = d.get("edits") or {}
                if not isinstance(raw, dict) or set(raw) - PAIR_EDITABLE:
                    raise ValidationError({"edits": f"a pair row can change: {', '.join(sorted(PAIR_EDITABLE))}"})
                decision["edits"] = {**decision.get("edits", {}),
                                     **{k: _short_text(v, 30, k) for k, v in raw.items()}}
                decisions[d["key"]] = decision
                batch.settings, batch.decisions = settings, decisions
                batch.save(update_fields=["settings", "decisions", "updated_at"])
                return
            if not d["key"].startswith("mouse:"):
                raise ValidationError({"edits": "only mouse and pair rows can be edited"})
            edits = _clean_edits(d.get("edits") or {}, analysis)
            merged = dict(decision.get("edits", {}))
            for name, value in edits.items():
                if name == "genotypes":
                    merged["genotypes"] = {**merged.get("genotypes", {}), **value}
                else:
                    merged[name] = value
            decision["edits"] = merged
        decisions[d["key"]] = decision
    elif kind == "confirm_code":
        _require(d, "code")
        for group in ("mice", "pairs", "founders"):
            for row in analysis.get(group, []):
                if any(i["code"] == d["code"] and i["level"] == "confirm" for i in row["issues"]):
                    decision = dict(decisions.get(row["key"], {}))
                    decision["accepted"] = sorted(set(decision.get("accepted", [])) | {d["code"]})
                    decisions[row["key"]] = decision
    elif kind == "primary_sheet":
        _require(d, "name")
        if d["name"] not in {s["name"] for s in analysis.get("sheets", []) if s["kind"] == "mice"}:
            raise ValidationError({"name": "not a mouse sheet in this file"})
        settings["primary_sheet"] = d["name"]
    elif kind == "close_empty_cages":
        settings["close_empty_cages"] = bool(d.get("value"))
    batch.settings, batch.decisions = settings, decisions
    batch.save(update_fields=["settings", "decisions", "updated_at"])


class ImportViewSet(LabScoped, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = ImportBatch.objects.select_related("created_by", "lab")
    serializer_class = BatchSerializer
    write_role = "manager"
    parser_classes = [JSONParser, MultiPartParser]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_superuser:
            return qs
        managed = Membership.objects.filter(user=user, role__in=["manager", "admin"]).values("lab")
        return qs.filter(lab__in=managed)

    def _detail(self, batch: ImportBatch, analysis: dict | None = None) -> Response:
        data = BatchSerializer(batch).data
        if batch.status == ImportBatch.Status.REVIEW:
            data["analysis"] = analysis if analysis is not None else run_analysis(batch)
        return Response(data)

    def retrieve(self, request, *args, **kwargs):
        return self._detail(self.get_object())

    def create(self, request, *args, **kwargs):
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > MAX_REQUEST_BYTES:   # before anything reads (and spools) the body
            raise ValidationError({"file": "the file is larger than 10 MB"})
        lab = self.request_lab()
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "attach an .xlsx or .csv file"})
        name = upload.name.rsplit("/", 1)[-1][:200]
        if not name.lower().endswith(ALLOWED_SUFFIXES):
            raise ValidationError({"file": "only .xlsx and .csv files can be imported"})
        if upload.size > MAX_UPLOAD_BYTES:
            raise ValidationError({"file": "the file is larger than 10 MB"})
        try:
            parsed = read_workbook(upload.read(), name)
        except Exception:  # a corrupt or password-protected workbook; don't echo parser internals
            raise ValidationError({"file": "couldn't read this file. Save it again from Excel as .xlsx "
                                           "(not password-protected) and retry."}) from None
        batch = ImportBatch.objects.create(lab=lab, created_by=request.user, filename=name, parsed=parsed)
        return Response(self._detail(batch).data, status=status.HTTP_201_CREATED)

    def _reviewable(self, lock: bool = False) -> ImportBatch:
        batch = self.get_object()
        if lock:
            batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
        if batch.status != ImportBatch.Status.REVIEW:
            raise ValidationError({"detail": f"this import is already {batch.status}"})
        return batch

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        body = DecisionIn(data=request.data)
        body.is_valid(raise_exception=True)
        d = body.validated_data
        with transaction.atomic():
            batch = self._reviewable(lock=True)
            apply_decision(batch, d, run_analysis(batch))
            emit("import.decided", lab=batch.lab, actor=request.user, payload={
                "import": batch.pk, "type": d["type"], "key": d.get("key") or d.get("column") or d.get("code") or "",
                "action": d.get("action", ""), "value": d.get("value") if isinstance(d.get("value"), (str, bool)) else None,
                "edited": sorted(d.get("edits") or {})})
        return self._detail(batch)

    @action(detail=True, methods=["post"])
    def commit(self, request, pk=None):
        batch = self._reviewable()
        commit_batch(batch, actor=request.user)
        batch.refresh_from_db()
        return self._detail(batch)

    @action(detail=True, methods=["post"])
    def discard(self, request, pk=None):
        with transaction.atomic():
            batch = self._reviewable(lock=True)
            batch.status, batch.parsed = ImportBatch.Status.DISCARDED, {}
            batch.save(update_fields=["status", "parsed", "updated_at"])
            emit("import.discarded", lab=batch.lab, actor=request.user,
                 payload={"import": batch.pk, "file": batch.filename})
        return self._detail(batch)


router.register("imports", ImportViewSet)

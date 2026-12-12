"""Upload a file or a photograph, read it, review what it says, then apply what you confirmed.

Every endpoint here stops at a proposal. The only writes are in the two apply actions, which use
the values the person sent back from the review screen and go through colony.services like any
other change (CLAUDE.md rule 9).
"""

from __future__ import annotations

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from colony.api import LabScoped, router

from . import service
from .models import Reading
from .serializers import ApplyCageCardIn, ApplyGenotypesIn, ReadingSerializer
from .vision import VisionError

MAX_UPLOAD = 5 * 1024 * 1024


def _error(message: str, code=status.HTTP_400_BAD_REQUEST):
    return Response({"detail": message}, status=code)


def _file(request):
    uploaded = request.FILES.get("file")
    if uploaded is None:
        return None, _error("Attach a file to upload.")
    if uploaded.size > MAX_UPLOAD:
        return None, _error("That file is over 5 MB.")
    return uploaded, None


class ReadingViewSet(LabScoped, viewsets.ReadOnlyModelViewSet):
    """Readings waiting for someone, and the ones already applied or dropped."""

    queryset = Reading.objects.select_related("lab", "created_by")
    serializer_class = ReadingSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        state = self.request.query_params.get("status")
        if state:
            qs = qs.filter(status=state)
        kind = self.request.query_params.get("kind")
        if kind:
            qs = qs.filter(kind=kind)
        return qs.order_by("-created_at", "-pk")

    # ── reading something in ────────────────────────────────────────────────

    @action(detail=False, methods=["post"], url_path="genotype-file")
    def genotype_file(self, request):
        """A results export: Transnetyx, a core facility's sheet, or your own spreadsheet."""
        lab = self.request_lab()
        uploaded, problem = _file(request)
        if problem:
            return problem
        try:
            reading = service.read_genotype_file(
                lab, uploaded.read(), filename=uploaded.name,
                source=request.data.get("source", ""), actor=request.user)
        except service.IntakeError as exc:
            return _error(str(exc))
        return Response(ReadingSerializer(reading).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="gel-photo")
    def gel_photo(self, request):
        """A photograph of an agarose gel. It reports bands; the call stays yours."""
        lab = self.request_lab()
        uploaded, problem = _file(request)
        if problem:
            return problem
        lanes = request.data.get("lane_labels")
        if isinstance(lanes, str):
            import json
            try:
                lanes = json.loads(lanes)
            except ValueError:
                return _error("lane_labels should be a JSON object of lane number to animal ID.")
        try:
            reading = service.read_gel_photo(
                lab, uploaded.read(), filename=uploaded.name,
                locus_id=request.data.get("locus") or None,
                lane_labels=lanes if isinstance(lanes, dict) else None,
                note=request.data.get("note", ""), actor=request.user)
        except (service.IntakeError, VisionError) as exc:
            return _error(str(exc))
        return Response(ReadingSerializer(reading).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="cage-card")
    def cage_card(self, request):
        """A photograph of a cage card, transcribed and lined up against the colony."""
        lab = self.request_lab()
        uploaded, problem = _file(request)
        if problem:
            return problem
        try:
            reading = service.read_cage_card(
                lab, uploaded.read(), filename=uploaded.name,
                cage_barcode=request.data.get("cage_barcode", ""), actor=request.user)
        except (service.IntakeError, VisionError) as exc:
            return _error(str(exc))
        return Response(ReadingSerializer(reading).data, status=status.HTTP_201_CREATED)

    # ── acting on what was read ─────────────────────────────────────────────

    @action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        reading = self.get_object()
        self.request_lab()                       # applying is a write, so it needs the role
        try:
            if reading.kind == Reading.Kind.CAGE_CARD:
                wanted = ApplyCageCardIn(data=request.data)
                wanted.is_valid(raise_exception=True)
                result = service.apply_cage_card(reading, wanted.validated_data, actor=request.user)
            else:
                wanted = ApplyGenotypesIn(data=request.data)
                wanted.is_valid(raise_exception=True)
                result = service.apply_genotypes(reading, wanted.validated_data["rows"],
                                                 actor=request.user)
        except service.IntakeError as exc:
            return _error(str(exc))
        return Response({"reading": ReadingSerializer(reading).data, "result": result})

    @action(detail=True, methods=["post"])
    def discard(self, request, pk=None):
        self.request_lab()
        try:
            reading = service.discard(self.get_object())
        except service.IntakeError as exc:
            return _error(str(exc))
        return Response(ReadingSerializer(reading).data)


router.register("readings", ReadingViewSet)

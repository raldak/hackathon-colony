"""
POST /api/pk-assistant/  {"compound": "metformin", "lab": <id>}

Summarizes published mouse pharmacokinetics and dosing for one compound, every number checked
against the records the sources returned, and drafts dose groups for a person to confirm.

This endpoint writes nothing. The draft it returns is a proposal: groups are created only when a
person confirms them on the study page, through the ordinary groups endpoint. Doses shown here are
literature summaries, not approvals (CLAUDE.md).

What leaves the app: the compound name and public identifiers. No colony record ever does.
"""

from __future__ import annotations

from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from addons.assistant_core.loop import AssistantError
from colony.permissions import resolve_lab

from .service import QuestionRejected, draft_groups, explore


class CompoundIn(serializers.Serializer):
    compound = serializers.CharField(max_length=200)
    levels = serializers.IntegerField(required=False, default=2, min_value=1, max_value=4)
    refresh = serializers.BooleanField(required=False, default=False)


class PkAssistantView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "assistant"

    def post(self, request):
        lab = resolve_lab(request, "viewer")     # must belong to a lab; reading is enough
        form = CompoundIn(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            payload = explore(form.validated_data["compound"],
                              species=lab.species_info,
                              use_cache=not form.validated_data["refresh"])
        except QuestionRejected as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except AssistantError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        answer = {**payload["answer"], "compound": payload["answer"].get("compound") or payload["compound"]}
        payload["draft"] = draft_groups(answer, levels=form.validated_data["levels"],
                                        species_key=lab.species_info.key)
        return Response(payload)

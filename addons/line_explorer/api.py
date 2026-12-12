"""
POST /api/line-explorer/  {"question": "where is Vil1-cre active?", "lab": <id>}

Answers a question about a public recombinase line from MGI and PubMed, with every citation checked
against the records the sources returned. Any member of the lab (viewer and up) may ask; each
question costs model tokens and outside requests, so it is throttled per user.

What leaves the app: the typed question and public identifiers. No colony record ever does.
"""

from __future__ import annotations

from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from addons.assistant_core.loop import AssistantError
from colony.permissions import resolve_lab

from .service import QuestionRejected, explore


class QuestionIn(serializers.Serializer):
    question = serializers.CharField(max_length=400)
    refresh = serializers.BooleanField(required=False, default=False)


class LineExplorerView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "assistant"

    def post(self, request):
        resolve_lab(request, "viewer")           # must belong to a lab; reading is enough
        form = QuestionIn(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            payload = explore(form.validated_data["question"],
                              use_cache=not form.validated_data["refresh"])
        except QuestionRejected as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except AssistantError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(payload)

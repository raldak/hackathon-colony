"""
The two endpoints the public pages need, both readable without an account.

POST /api/feedback/   send a bug report. Open to anyone, because someone who hits a bug on the
                      sign-in page has no account to report it with. Throttled per IP.
GET  /api/site-info/  the contact details and links this deployment is configured with, so the
                      Contact page shows real values instead of placeholders baked into the code.

Nothing here reads colony data. Reports are listed only in the Django admin, to staff.
"""

from __future__ import annotations

from django.conf import settings
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import BugReport


class BugReportIn(serializers.ModelSerializer):
    class Meta:
        model = BugReport
        fields = ["kind", "summary", "detail", "page", "reply_to"]


class FeedbackView(APIView):
    """Anyone may report a problem. Only `summary` is required; nothing identifies the reporter."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "feedback"

    def post(self, request):
        form = BugReportIn(data=request.data)
        form.is_valid(raise_exception=True)
        user = request.user if request.user.is_authenticated else None
        report = form.save(reported_by=user)
        return Response({"id": report.id,
                         "detail": "Thank you — this has been recorded."}, status=201)


class SiteInfoView(APIView):
    """What this deployment says about itself. Empty fields mean nobody has filled them in yet."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response(settings.COLONY_SITE)

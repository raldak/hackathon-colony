"""HTTP for the strain finder: one search endpoint and the lab's wish list."""

from __future__ import annotations

from rest_framework import serializers, viewsets
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from colony.api import LabScoped, resolve_lab, router

from .models import WishListEntry
from .service import QueryRejected, find


class WishListSerializer(serializers.ModelSerializer):
    added_by_name = serializers.CharField(source="added_by.get_username", read_only=True, default="")
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = WishListEntry
        fields = ["id", "lab", "symbol", "allele_name", "mgi_id", "repository", "order_url",
                  "form", "why", "status", "status_label", "note", "added_by", "added_by_name",
                  "created_at", "updated_at"]
        read_only_fields = ["added_by", "created_at", "updated_at"]


class StrainFinderView(APIView):
    """GET /api/strain-finder/?q=Mfn2&lab=1 — read-only, so a viewer may run it."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "assistant"

    def get(self, request):
        lab = resolve_lab(request, "viewer")
        try:
            return Response(find(lab, request.query_params.get("q", "")))
        except QueryRejected as error:
            return Response({"detail": str(error)}, status=400)


class WishListViewSet(LabScoped, viewsets.ModelViewSet):
    queryset = WishListEntry.objects.select_related("lab", "added_by").all()
    serializer_class = WishListSerializer
    filterset_fields = ["status"]

    def perform_create(self, serializer):
        serializer.save(added_by=self.request.user)


router.register("wish-list", WishListViewSet, basename="wish-list")

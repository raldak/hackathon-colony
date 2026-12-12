from __future__ import annotations

from rest_framework import serializers

from .models import Reading


class ReadingSerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True,
                                            default=None)

    class Meta:
        model = Reading
        fields = ("id", "lab", "kind", "kind_label", "status", "filename", "source", "proposal",
                  "result", "created_by_name", "created_at", "applied_at")
        read_only_fields = fields


class ApplyGenotypesIn(serializers.Serializer):
    """What the review screen sends back. The proposal is not consulted when applying."""
    rows = serializers.ListField(child=serializers.DictField(), allow_empty=False, max_length=2000)


class ApplyCageCardIn(serializers.Serializer):
    cage_barcode = serializers.CharField(max_length=40)
    kind = serializers.CharField(max_length=12, required=False, allow_blank=True)
    animals = serializers.ListField(child=serializers.DictField(), allow_empty=True, max_length=200)

"""Serializers for studies. Validation that is about biology lives in services, not here."""

from __future__ import annotations

from rest_framework import serializers

from .models import (Assignment, AssaySession, Box, CollectionSchema, DosingEvent, Experiment, Freezer,
                     Group, HistologyPrep, Measurement, Rack, Sample, Timepoint)


class GroupSerializer(serializers.ModelSerializer):
    label = serializers.CharField(read_only=True)
    assigned = serializers.SerializerMethodField()

    class Meta:
        model = Group
        fields = ("id", "name", "code", "label", "is_control", "treatment", "dose", "dose_units",
                  "route", "vehicle", "schedule", "target_n", "position", "assigned", "notes")

    def get_assigned(self, group) -> int:
        return group.assignments.filter(status=Assignment.Status.ASSIGNED).count()


class TimepointSerializer(serializers.ModelSerializer):
    class Meta:
        model = Timepoint
        fields = ("id", "label", "minutes_after_dose", "position", "terminal", "notes")


class ExperimentSerializer(serializers.ModelSerializer):
    groups = GroupSerializer(many=True, read_only=True)
    timepoints = TimepointSerializer(many=True, read_only=True)
    on_study = serializers.SerializerMethodField()
    # The bench sheet prints these, and a printed sheet with no protocol number on it is not one
    # anybody should be carrying into a procedure room.
    protocol_number = serializers.CharField(source="protocol.number", read_only=True, default=None)
    lead_name = serializers.SerializerMethodField()
    lab_name = serializers.CharField(source="lab.name", read_only=True)

    class Meta:
        model = Experiment
        fields = ("id", "code", "title", "aim", "compound", "protocol", "protocol_number",
                  "lead_name", "lab_name", "status", "starts_on",
                  "ends_on", "blinded", "randomization_seed", "randomized_on", "groups",
                  "timepoints", "on_study", "notes")
        read_only_fields = ("status", "randomization_seed", "randomized_on")

    def get_on_study(self, experiment) -> int:
        return experiment.assignments.filter(status=Assignment.Status.ASSIGNED).count()

    def get_lead_name(self, experiment) -> str:
        lead = experiment.lead
        if lead is None:
            return ""
        return lead.get_full_name() or lead.get_username()


class DoseSerializer(serializers.ModelSerializer):
    class Meta:
        model = DosingEvent
        fields = ("id", "given_at", "amount", "units", "route", "volume_ml", "body_weight_g",
                  "sequence", "notes")


class AssignmentSerializer(serializers.ModelSerializer):
    mouse_uid = serializers.CharField(source="mouse.uid", read_only=True)
    sex = serializers.CharField(source="mouse.sex", read_only=True)
    cage_barcode = serializers.CharField(source="mouse.cage.barcode", read_only=True, default=None)
    group_label = serializers.CharField(source="group.label", read_only=True)
    doses = DoseSerializer(many=True, read_only=True)

    class Meta:
        model = Assignment
        fields = ("id", "experiment", "group", "group_label", "mouse", "mouse_uid", "sex",
                  "cage_barcode", "assigned_on", "status", "ended_on", "exclusion_reason",
                  "animal_label", "baseline_weight_g", "doses", "notes")
        read_only_fields = ("status", "ended_on", "exclusion_reason")


class HistologySerializer(serializers.ModelSerializer):
    sample_uid = serializers.CharField(source="sample.uid", read_only=True)
    tissue = serializers.CharField(source="sample.tissue", read_only=True)
    mouse_uid = serializers.CharField(source="sample.mouse.uid", read_only=True)
    stage_label = serializers.CharField(source="get_stage_display", read_only=True)
    fixative_label = serializers.CharField(read_only=True)
    medium_label = serializers.CharField(source="get_medium_display", read_only=True)
    hours_in_fixative = serializers.SerializerMethodField()
    stain_list = serializers.ListField(child=serializers.CharField(), read_only=True)

    class Meta:
        model = HistologyPrep
        fields = ("id", "sample", "sample_uid", "tissue", "mouse_uid", "stage", "stage_label",
                  "fixative", "fixative_other", "fixative_label", "into_fixative_at",
                  "out_of_fixative_at", "hours_in_fixative", "medium", "medium_label", "cassette",
                  "block", "orientation", "stains", "stain_list", "sections_cut",
                  "section_microns", "notes")
        read_only_fields = fields

    def get_hours_in_fixative(self, prep) -> float | None:
        hours = prep.hours_in_fixative()
        return None if hours is None else round(hours, 1)


class HistologyIn(serializers.Serializer):
    fixative = serializers.ChoiceField(choices=HistologyPrep.Fixative.values, required=False,
                                       default=HistologyPrep.Fixative.NBF)
    fixative_other = serializers.CharField(max_length=60, required=False, allow_blank=True,
                                           default="")
    into_fixative_at = serializers.DateTimeField(required=False, allow_null=True)
    medium = serializers.ChoiceField(choices=HistologyPrep.Medium.values, required=False,
                                     default=HistologyPrep.Medium.NONE)
    cassette = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    orientation = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    stains = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class HistologyStageIn(serializers.Serializer):
    stage = serializers.ChoiceField(choices=HistologyPrep.Stage.values)
    out_of_fixative_at = serializers.DateTimeField(required=False, allow_null=True)
    medium = serializers.ChoiceField(choices=HistologyPrep.Medium.values, required=False,
                                     allow_blank=True, default="")
    block = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    sections_cut = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    section_microns = serializers.FloatField(required=False, allow_null=True, min_value=0)
    stains = serializers.CharField(max_length=200, required=False, allow_null=True)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class SampleSerializer(serializers.ModelSerializer):
    mouse_uid = serializers.CharField(source="mouse.uid", read_only=True)
    location = serializers.CharField(read_only=True)
    timepoint_label = serializers.CharField(source="timepoint.label", read_only=True, default=None)
    minutes_after_dose = serializers.SerializerMethodField()
    histology = HistologySerializer(read_only=True)

    class Meta:
        model = Sample
        fields = ("id", "uid", "barcode", "mouse", "mouse_uid", "assignment", "timepoint",
                  "timepoint_label", "tissue", "collected_at", "preservation", "amount",
                  "amount_units", "status", "box", "position", "location", "minutes_after_dose",
                  "histology", "notes")
        read_only_fields = ("status", "box", "position")

    def get_minutes_after_dose(self, sample) -> float | None:
        minutes = sample.minutes_after_dose()
        return None if minutes is None else round(minutes, 1)


class FreezerSerializer(serializers.ModelSerializer):
    racks = serializers.SerializerMethodField()
    owner_name = serializers.CharField(source="lab.name", read_only=True)
    shared_with_names = serializers.SerializerMethodField()

    class Meta:
        model = Freezer
        fields = ("id", "name", "temperature_c", "location", "racks",
                  "lab", "owner_name", "shared_with", "shared_with_names")
        read_only_fields = ("lab",)

    def get_racks(self, freezer) -> list[dict]:
        return [{"id": rack.pk, "name": rack.name} for rack in freezer.racks.all()]

    def get_shared_with_names(self, freezer) -> list[str]:
        return [lab.name for lab in freezer.shared_with.all()]


class RackSerializer(serializers.ModelSerializer):
    freezer_name = serializers.CharField(source="freezer.name", read_only=True)

    class Meta:
        model = Rack
        fields = ("id", "freezer", "freezer_name", "name")


class BoxSerializer(serializers.ModelSerializer):
    freezer_name = serializers.CharField(source="rack.freezer.name", read_only=True)
    rack_name = serializers.CharField(source="rack.name", read_only=True)
    capacity = serializers.IntegerField(read_only=True)
    used = serializers.SerializerMethodField()

    class Meta:
        model = Box
        fields = ("id", "name", "rack", "rack_name", "freezer_name", "rows", "columns",
                  "capacity", "used", "contents")

    def get_used(self, box) -> int:
        return box.samples.filter(status=Sample.Status.STORED).count()


# ── request bodies ──────────────────────────────────────────────────────────

class CohortSearchIn(serializers.Serializer):
    strain = serializers.IntegerField(required=False, allow_null=True)
    sex = serializers.ChoiceField(choices=["M", "F", ""], required=False, default="")
    min_age_days = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    max_age_days = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    genotype = serializers.DictField(child=serializers.CharField(max_length=60), required=False)
    seed = serializers.CharField(max_length=40, required=False, allow_blank=True)
    balance_by = serializers.ListField(child=serializers.ChoiceField(choices=["sex", "litter", "cage"]),
                                       required=False, default=["sex"])
    by_weight = serializers.BooleanField(required=False, default=False)
    per_group = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def validate(self, data):
        if (data.get("min_age_days") is not None and data.get("max_age_days") is not None
                and data["min_age_days"] > data["max_age_days"]):
            raise serializers.ValidationError({"max_age_days": "the oldest age must not be below the youngest"})
        return data


class AssignIn(serializers.Serializer):
    group = serializers.IntegerField()
    mouse = serializers.IntegerField()
    animal_label = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    baseline_weight_g = serializers.FloatField(required=False, allow_null=True, min_value=0)


class ExcludeIn(serializers.Serializer):
    reason = serializers.CharField(max_length=200)
    on = serializers.DateField(required=False, allow_null=True)


class DoseIn(serializers.Serializer):
    given_at = serializers.DateTimeField(required=False, allow_null=True)
    amount = serializers.FloatField(required=False, allow_null=True, min_value=0)
    units = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    route = serializers.CharField(max_length=10, required=False, allow_blank=True, default="")
    volume_ml = serializers.FloatField(required=False, allow_null=True, min_value=0)
    body_weight_g = serializers.FloatField(required=False, allow_null=True, min_value=0)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class CollectIn(serializers.Serializer):
    mouse = serializers.IntegerField()
    tissue = serializers.CharField(max_length=60)
    uid = serializers.CharField(max_length=40)
    assignment = serializers.IntegerField(required=False, allow_null=True)
    timepoint = serializers.IntegerField(required=False, allow_null=True)
    collected_at = serializers.DateTimeField(required=False, allow_null=True)
    preservation = serializers.ChoiceField(choices=Sample.Preservation.values, required=False,
                                           default=Sample.Preservation.SNAP_FROZEN)
    amount = serializers.FloatField(required=False, allow_null=True, min_value=0)
    amount_units = serializers.CharField(max_length=12, required=False, allow_blank=True, default="")
    barcode = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class SchemaItemIn(serializers.Serializer):
    tissue = serializers.CharField(max_length=60)
    preservation = serializers.ChoiceField(choices=Sample.Preservation.values,
                                           default=Sample.Preservation.SNAP_FROZEN)
    amount = serializers.FloatField(required=False, allow_null=True, min_value=0)
    amount_units = serializers.CharField(max_length=12, required=False, allow_blank=True, default="")


class CollectionSchemaSerializer(serializers.ModelSerializer):
    tissue_count = serializers.IntegerField(read_only=True)
    items = SchemaItemIn(many=True)

    class Meta:
        model = CollectionSchema
        fields = ["id", "name", "purpose", "items", "tissue_count", "notes"]

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("a schema with no tissues collects nothing")
        if len(items) > 60:
            raise serializers.ValidationError("that is more tissues than one necropsy takes")
        seen = set()
        for item in items:
            key = (item["tissue"].strip().lower(), item["preservation"])
            if key in seen:
                raise serializers.ValidationError(
                    f"{item['tissue']} is listed twice with the same preservation")
            seen.add(key)
        return items


class CollectBatchIn(serializers.Serializer):
    """Several animals, the same set of tissues, one atomic write."""
    mice = serializers.ListField(child=serializers.IntegerField(), allow_empty=False, max_length=200)
    schema = serializers.IntegerField(required=False, allow_null=True)
    items = SchemaItemIn(many=True, required=False)
    collected_at = serializers.DateTimeField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")

    def validate(self, data):
        if not data.get("schema") and not data.get("items"):
            raise serializers.ValidationError("choose a schema or list the tissues")
        return data


class StoreIn(serializers.Serializer):
    box = serializers.IntegerField()
    position = serializers.CharField(max_length=8)


class UseIn(serializers.Serializer):
    status = serializers.ChoiceField(choices=[Sample.Status.USED_UP, Sample.Status.DISCARDED,
                                              Sample.Status.SHIPPED])
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")

class AssaySessionSerializer(serializers.ModelSerializer):
    title = serializers.CharField(read_only=True)
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    readings = serializers.SerializerMethodField()

    class Meta:
        model = AssaySession
        fields = ("id", "experiment", "kind", "kind_label", "label", "title", "performed_on",
                  "fast_hours", "challenge_dose", "challenge_units", "route", "readings", "notes")
        read_only_fields = ("experiment",)

    def get_readings(self, session) -> int:
        return session.measurements.count()


class MeasurementSerializer(serializers.ModelSerializer):
    mouse_uid = serializers.CharField(source="assignment.mouse.uid", read_only=True)
    group_label = serializers.CharField(source="assignment.group.label", read_only=True)

    class Meta:
        model = Measurement
        fields = ("id", "assignment", "mouse_uid", "group_label", "measure", "value", "units",
                  "recorded_on", "session", "minutes", "notes")
        read_only_fields = fields


class MeasurementRowIn(serializers.Serializer):
    assignment = serializers.IntegerField()
    measure = serializers.CharField(max_length=30)
    value = serializers.FloatField()
    units = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")
    recorded_on = serializers.DateField(required=False, allow_null=True)
    minutes = serializers.IntegerField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class MeasurementsIn(serializers.Serializer):
    """A screen's worth of readings. All of them land, or none do."""
    session = serializers.IntegerField(required=False, allow_null=True)
    rows = MeasurementRowIn(many=True)

    def validate_rows(self, rows):
        if not rows:
            raise serializers.ValidationError("nothing to record")
        if len(rows) > 500:
            raise serializers.ValidationError("too many readings in one go; send 500 at most")
        return rows


class AssaySessionIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=AssaySession.Kind.values,
                                   default=AssaySession.Kind.GTT)
    label = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    performed_on = serializers.DateField()
    fast_hours = serializers.FloatField(required=False, allow_null=True, min_value=0)
    challenge_dose = serializers.FloatField(required=False, allow_null=True, min_value=0)
    challenge_units = serializers.CharField(max_length=20, required=False, allow_blank=True,
                                            default="g/kg")
    route = serializers.ChoiceField(choices=Group.Route.values, required=False, allow_blank=True,
                                    default="")
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")

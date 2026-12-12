"""API representations. Record serializers render models; *In serializers parse workflow inputs."""

from __future__ import annotations

from rest_framework import serializers

from .models import Allele, Cage, Event, Litter, Locus, Mating, Mouse, Protocol, Strain, Task


# ── records ─────────────────────────────────────────────────────────────────

class AlleleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Allele
        fields = ["id", "locus", "symbol", "name", "is_wild_type"]


class LocusSerializer(serializers.ModelSerializer):
    alleles = AlleleSerializer(many=True, read_only=True)

    class Meta:
        model = Locus
        fields = ["id", "symbol", "label", "inheritance", "chromosome", "position_cm", "assay", "alleles"]


class StrainSerializer(serializers.ModelSerializer):
    class Meta:
        model = Strain
        fields = ["id", "name", "common_name", "background", "is_inbred", "source_id", "loci",
                  "weaned_per_litter", "notes"]


class ProtocolSerializer(serializers.ModelSerializer):
    animals_used = serializers.IntegerField(source="mice.count", read_only=True)

    class Meta:
        model = Protocol
        fields = ["id", "number", "title", "approved_on", "expires_on", "animal_limit", "animals_used", "is_active"]


class CageSerializer(serializers.ModelSerializer):
    residents = serializers.SerializerMethodField()
    occupants = serializers.SerializerMethodField()
    capacity = serializers.IntegerField(read_only=True)
    protocol_number = serializers.CharField(source="protocol.number", read_only=True, default=None)

    class Meta:
        model = Cage
        fields = ["id", "barcode", "kind", "status", "rack", "position", "protocol",
                  "protocol_number", "cost_center", "max_occupancy", "capacity", "opened_on",
                  "closed_on", "residents", "occupants", "extra", "notes"]
        read_only_fields = ["status", "closed_on"]
        extra_kwargs = {"barcode": {"required": False}}

    def get_residents(self, cage):
        return list(cage.residents().values_list("uid", flat=True))

    def get_occupants(self, cage):
        """Who is in here, enough to read a cage card from a list: sex, age, line.

        The cage list needs this on every tile, so it comes with the cage rather than as one
        request per cage.
        """
        return [{"id": m.pk, "uid": m.uid, "sex": m.sex, "age_days": m.age_days(),
                 "dob": m.dob.isoformat() if m.dob else None,
                 "strain_name": str(m.strain) if m.strain else None,
                 "notes": m.notes}
                for m in cage.residents().select_related("strain").order_by("uid")]


class MouseSerializer(serializers.ModelSerializer):
    age_days = serializers.SerializerMethodField()
    genotypes = serializers.SerializerMethodField()
    cage_barcode = serializers.CharField(source="cage.barcode", read_only=True, default=None)
    sire_uid = serializers.CharField(source="sire.uid", read_only=True, default=None)
    dam_uid = serializers.CharField(source="dam.uid", read_only=True, default=None)
    strain_name = serializers.CharField(source="strain.__str__", read_only=True, default=None)
    initial_genotypes = serializers.DictField(child=serializers.CharField(), write_only=True, required=False,
                                              help_text='Founders only, e.g. {"Dele1": "fl/fl"}')

    class Meta:
        model = Mouse
        fields = ["id", "uid", "ear_tag", "sex", "dob", "age_days", "strain", "strain_name",
                  "generation", "status",
                  "exit_date", "exit_reason", "cage", "cage_barcode", "litter", "sire", "sire_uid", "dam",
                  "dam_uid", "protocol", "origin", "source", "genotypes", "initial_genotypes", "extra", "notes"]
        read_only_fields = ["status", "exit_date", "exit_reason", "litter", "sire", "dam"]
        extra_kwargs = {"uid": {"required": False}}

    def get_age_days(self, mouse):
        return mouse.age_days()

    def get_genotypes(self, mouse):
        return [{"locus": g.locus.symbol, "value": g.value, "status": g.status, "method": g.method}
                for g in mouse.genotypes.all()]


class MatingSerializer(serializers.ModelSerializer):
    sires = serializers.SerializerMethodField()
    current_sires = serializers.SerializerMethodField()
    dams = serializers.SerializerMethodField()
    cage_barcode = serializers.CharField(source="cage.barcode", read_only=True)

    class Meta:
        model = Mating
        fields = ["id", "code", "cage", "cage_barcode", "kind", "status", "setup_date", "end_date",
                  "strain_produced", "purpose", "plug_date", "notes", "sires", "current_sires", "dams"]
        read_only_fields = ["code", "cage", "kind", "status", "setup_date", "end_date", "strain_produced"]

    def get_sires(self, mating):
        """Every male that has served in this cage, once each."""
        return list(dict.fromkeys(m.mouse.uid for m in mating.members.all() if m.role == "sire"))

    def get_current_sires(self, mating):
        """The male in the cage now (empty while the dams are on their own)."""
        return [m.mouse.uid for m in mating.members.all() if m.role == "sire" and m.left_on is None]

    def get_dams(self, mating):
        return [m.mouse.uid for m in mating.members.all() if m.role == "dam"]


class LitterSerializer(serializers.ModelSerializer):
    age_days = serializers.IntegerField(read_only=True)
    dam_uid = serializers.CharField(source="dam.uid", read_only=True, default=None)
    sire_uid = serializers.CharField(source="sire.uid", read_only=True, default=None)

    class Meta:
        model = Litter
        fields = ["id", "code", "mating", "dam", "dam_uid", "sire_uid", "paternity_uncertain", "birth_date", "age_days", "born_total", "born_alive",
                  "status", "weaned_on", "weaned_count", "notes"]
        read_only_fields = fields


class TaskSerializer(serializers.ModelSerializer):
    cage_barcode = serializers.CharField(source="cage.barcode", read_only=True, default=None)
    mouse_uid = serializers.CharField(source="mouse.uid", read_only=True, default=None)
    # The username, not the row id: a task list is read by people, and "assigned to 7" tells
    # nobody anything. Assignment itself goes through POST /api/tasks/{id}/assign/.
    assigned_to = serializers.CharField(source="assigned_to.username", read_only=True, default=None)

    class Meta:
        model = Task
        fields = ["id", "rule", "key", "title", "detail", "due_on", "priority", "status", "snoozed_until",
                  "auto_resolved", "assigned_to", "mouse", "mouse_uid", "cage", "cage_barcode", "mating",
                  "litter"]
        read_only_fields = fields


class EventSerializer(serializers.ModelSerializer):
    actor = serializers.CharField(source="actor.username", read_only=True, default=None)
    mouse = serializers.CharField(source="mouse.uid", read_only=True, default=None)
    cage = serializers.CharField(source="cage.barcode", read_only=True, default=None)

    class Meta:
        model = Event
        fields = ["id", "kind", "occurred_at", "effective_date", "actor", "mouse", "cage", "mating", "litter",
                  "payload"]
        read_only_fields = fields


# ── workflow inputs ─────────────────────────────────────────────────────────

class MatingIn(serializers.Serializer):
    sire = serializers.CharField(required=False, allow_blank=True,
                                 help_text="Sire ID; leave out for a breeding cage that gets its male later")
    dams = serializers.ListField(child=serializers.CharField(), min_length=1, help_text="Dam IDs")
    cage = serializers.CharField(required=False, help_text="Existing cage barcode; omit to open a breeding cage")
    setup_date = serializers.DateField(required=False)
    kind = serializers.ChoiceField(choices=Mating.Kind.choices, required=False)
    strain_produced = serializers.PrimaryKeyRelatedField(queryset=Strain.objects.all(), required=False)
    purpose = serializers.CharField(required=False, allow_blank=True, default="")


class AddSireIn(serializers.Serializer):
    sire = serializers.CharField(help_text="Male's ID; if he's in another breeding cage he leaves it that day")
    on = serializers.DateField(required=False)


class RemoveSireIn(serializers.Serializer):
    on = serializers.DateField(required=False)
    to_cage = serializers.CharField(required=False, allow_blank=True,
                                    help_text="Cage barcode to move him to; blank opens a new holding cage")


class LitterIn(serializers.Serializer):
    birth_date = serializers.DateField()
    born_total = serializers.IntegerField(min_value=0)
    born_alive = serializers.IntegerField(min_value=0, required=False)
    dam = serializers.CharField(required=False, help_text="Dam ID; required when a trio's dams differ")


class WeanIn(serializers.Serializer):
    males = serializers.IntegerField(min_value=0)
    females = serializers.IntegerField(min_value=0)
    weaned_on = serializers.DateField(required=False)


class ExitIn(serializers.Serializer):
    status = serializers.ChoiceField(choices=[c for c in Mouse.Status.choices if c[0] != Mouse.Status.ALIVE])
    on = serializers.DateField(required=False)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class GenotypeIn(serializers.Serializer):
    locus = serializers.CharField(help_text="Locus symbol")
    value = serializers.CharField(help_text="e.g. fl/+ ; Tg/0 ; Gfp/Y")
    method = serializers.CharField(required=False, default="PCR")
    sample_id = serializers.CharField(required=False, allow_blank=True, default="")
    assayed_on = serializers.DateField(required=False)


class PlannerIn(serializers.Serializer):
    loci = serializers.ListField(child=serializers.CharField(), min_length=1, help_text="Locus symbols")
    sire = serializers.DictField(child=serializers.CharField(allow_blank=True))
    dam = serializers.DictField(child=serializers.CharField(allow_blank=True))
    target = serializers.DictField(child=serializers.CharField(), required=False, default=dict,
                                   help_text='Wanted genotypes, e.g. {"Dele1": "fl/fl", "Cre": "Tg/0"}')
    target_sex = serializers.ChoiceField(choices=["M", "F"], required=False, allow_null=True, default=None)
    animals_needed = serializers.IntegerField(min_value=0, required=False, default=0)
    confidence = serializers.FloatField(min_value=0.5, max_value=0.999, required=False, default=0.9)
    weaned_per_litter = serializers.FloatField(min_value=0.5, required=False)

"""
Django admin: a usable v0 interface for reference data, browsing, and corrections.

Admin saves models directly and skips colony.services (no validation workflow,
no events). Use it for setup (labs, strains, loci, protocols, rooms) and
corrections; run day-to-day workflows through the API or your own UI.

Admin never deletes colony records (labs, cages, mice, matings, litters; CLAUDE.md
rule 4), and genotypes are read-only here because only colony.services
canonicalizes them. Record genotypes through the API.
"""

from django.contrib import admin

from . import models as m


class NoDelete:
    """Mice leave through services.record_exit; matings and litters are history. Nothing is deleted."""

    def has_delete_permission(self, request, obj=None):
        return False


class MembershipInline(admin.TabularInline):
    model = m.Membership
    extra = 0
    autocomplete_fields = ["user"]


@admin.register(m.Lab)
class LabAdmin(NoDelete, admin.ModelAdmin):
    list_display = ["name", "id_prefix"]
    search_fields = ["name"]
    inlines = [MembershipInline]


class AlleleInline(admin.TabularInline):
    model = m.Allele
    extra = 1


@admin.register(m.Locus)
class LocusAdmin(admin.ModelAdmin):
    list_display = ["symbol", "label", "inheritance", "chromosome", "lab"]
    list_filter = ["lab", "inheritance"]
    search_fields = ["symbol", "label"]
    inlines = [AlleleInline]


@admin.register(m.Strain)
class StrainAdmin(admin.ModelAdmin):
    list_display = ["name", "common_name", "background", "is_inbred", "lab"]
    list_filter = ["lab", "is_inbred"]
    search_fields = ["name", "common_name"]
    filter_horizontal = ["loci"]


@admin.register(m.Protocol)
class ProtocolAdmin(admin.ModelAdmin):
    list_display = ["number", "title", "expires_on", "animal_limit", "is_active", "lab"]
    list_filter = ["lab", "is_active"]
    search_fields = ["number", "title"]


@admin.register(m.Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ["name", "building", "per_diem_rate"]
    search_fields = ["name"]


@admin.register(m.Rack)
class RackAdmin(admin.ModelAdmin):
    list_display = ["name", "room", "rows", "columns"]
    list_filter = ["room"]


class ResidentInline(admin.TabularInline):
    model = m.Mouse
    fk_name = "cage"
    fields = ["uid", "sex", "dob", "strain", "status"]
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = True
    verbose_name_plural = "live residents"

    def has_add_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).filter(status=m.Mouse.Status.ALIVE)


@admin.register(m.Cage)
class CageAdmin(NoDelete, admin.ModelAdmin):
    list_display = ["barcode", "kind", "status", "rack", "position", "alive", "cost_center", "lab"]
    list_filter = ["lab", "status", "kind"]
    search_fields = ["barcode"]
    inlines = [ResidentInline]

    @admin.display(description="Mice")
    def alive(self, obj):
        return obj.residents().count()


class GenotypeInline(admin.TabularInline):
    model = m.Genotype
    fields = ["locus", "value", "status", "method", "sample_id", "assayed_on"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class ObservationInline(admin.TabularInline):
    model = m.Observation
    fields = ["kind", "observed_on", "value", "unit", "text"]
    extra = 0
    can_delete = False


@admin.register(m.Mouse)
class MouseAdmin(NoDelete, admin.ModelAdmin):
    list_display = ["uid", "sex", "age", "strain", "generation", "genotype_summary", "cage", "status", "lab"]
    list_filter = ["lab", "status", "sex", "strain"]
    search_fields = ["uid", "ear_tag", "cage__barcode"]
    autocomplete_fields = ["cage", "sire", "dam", "litter", "strain", "protocol"]
    readonly_fields = ["created_at", "updated_at"]
    inlines = [GenotypeInline, ObservationInline]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("strain", "cage").prefetch_related("genotypes__locus")

    @admin.display(description="Age (d)")
    def age(self, obj):
        return obj.age_days()

    @admin.display(description="Genotype")
    def genotype_summary(self, obj):
        return "; ".join(f"{g.locus} {g.value or 'pending'}" for g in obj.genotypes.all())


class MatingMemberInline(admin.TabularInline):
    model = m.MatingMember
    extra = 0
    can_delete = False
    autocomplete_fields = ["mouse"]


class LitterInline(admin.TabularInline):
    model = m.Litter
    fields = ["code", "birth_date", "born_total", "born_alive", "status", "weaned_on", "weaned_count",
              "paternity_uncertain"]
    readonly_fields = ["paternity_uncertain"]  # cleared only by services.confirm_paternity
    extra = 0
    can_delete = False
    show_change_link = True


@admin.register(m.Mating)
class MatingAdmin(NoDelete, admin.ModelAdmin):
    list_display = ["code", "cage", "kind", "status", "setup_date", "strain_produced", "lab"]
    list_filter = ["lab", "status", "kind"]
    search_fields = ["code", "cage__barcode", "members__mouse__uid"]
    inlines = [MatingMemberInline, LitterInline]


@admin.register(m.Litter)
class LitterAdmin(NoDelete, admin.ModelAdmin):
    list_display = ["code", "mating", "birth_date", "age", "born_alive", "status", "weaned_on", "lab"]
    list_filter = ["lab", "status"]
    search_fields = ["code", "mating__code"]
    readonly_fields = ["paternity_uncertain"]  # cleared only by services.confirm_paternity

    @admin.display(description="Age (d)")
    def age(self, obj):
        return obj.age_days()


@admin.register(m.Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ["title", "priority", "due_on", "status", "rule", "assigned_to", "lab"]
    list_filter = ["lab", "status", "rule", "priority"]
    search_fields = ["title", "key"]


@admin.register(m.Event)
class EventAdmin(admin.ModelAdmin):
    """Read-only: the audit trail is append-only."""
    list_display = ["occurred_at", "kind", "effective_date", "mouse", "cage", "actor", "lab"]
    list_filter = ["lab", "kind"]
    search_fields = ["kind", "mouse__uid", "cage__barcode"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(m.CustomField)
class CustomFieldAdmin(admin.ModelAdmin):
    list_display = ["label", "target", "key", "type", "required", "lab"]
    list_filter = ["lab", "target"]

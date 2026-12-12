"""Admin for studies and samples: enough to set a study up and look at it before the screens exist.

Changes made here bypass addons.experiments.services, so the study invariants and the event trail
don't apply. Use it for setup (groups, timepoints, freezers) and for reading; do enrollment,
dosing and sample moves through the API or the screens.
"""

from django.contrib import admin

from .models import Assignment, Box, DosingEvent, Experiment, Freezer, Group, Rack, Sample, Timepoint


class GroupInline(admin.TabularInline):
    model = Group
    extra = 0


class TimepointInline(admin.TabularInline):
    model = Timepoint
    extra = 0


@admin.register(Experiment)
class ExperimentAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "lab", "status", "starts_on", "blinded")
    list_filter = ("lab", "status", "blinded")
    search_fields = ("code", "title", "compound")
    inlines = [GroupInline, TimepointInline]


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("mouse", "experiment", "group", "status", "assigned_on", "ended_on")
    list_filter = ("experiment", "status")
    search_fields = ("mouse__uid", "animal_label")
    autocomplete_fields = ("mouse",)


@admin.register(DosingEvent)
class DosingEventAdmin(admin.ModelAdmin):
    list_display = ("assignment", "sequence", "given_at", "amount", "units", "route")
    list_filter = ("route",)
    date_hierarchy = "given_at"


@admin.register(Sample)
class SampleAdmin(admin.ModelAdmin):
    list_display = ("uid", "mouse", "tissue", "collected_at", "timepoint", "status", "location")
    list_filter = ("lab", "status", "preservation", "tissue")
    search_fields = ("uid", "barcode", "mouse__uid")
    date_hierarchy = "collected_at"


@admin.register(Freezer)
class FreezerAdmin(admin.ModelAdmin):
    list_display = ("name", "lab", "temperature_c", "location")
    list_filter = ("lab",)


@admin.register(Box)
class BoxAdmin(admin.ModelAdmin):
    list_display = ("name", "rack", "rows", "columns", "capacity", "contents")


admin.site.register(Rack)

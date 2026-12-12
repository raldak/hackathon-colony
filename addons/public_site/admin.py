from django.contrib import admin

from .models import BugReport


@admin.register(BugReport)
class BugReportAdmin(admin.ModelAdmin):
    list_display = ("summary", "kind", "status", "page", "reported_by", "created_at")
    list_filter = ("status", "kind")
    search_fields = ("summary", "detail", "page")

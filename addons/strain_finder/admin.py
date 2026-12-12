from django.contrib import admin

from .models import WishListEntry


@admin.register(WishListEntry)
class WishListAdmin(admin.ModelAdmin):
    list_display = ("symbol", "allele_name", "repository", "status", "lab", "added_by")
    list_filter = ("status", "lab", "repository")
    search_fields = ("symbol", "allele_name", "mgi_id", "note", "why")

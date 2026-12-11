from django.conf import settings
from django.db import models

from colony.models import Lab


class ImportBatch(models.Model):
    """One uploaded spreadsheet under review. Rows stay here, not in the colony, until committed."""
    class Status(models.TextChoices):
        REVIEW = "review"
        COMMITTED = "committed"
        DISCARDED = "discarded"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="import_batches")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    filename = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REVIEW)
    parsed = models.JSONField(default=dict, help_text="What the reader found in the file")
    settings = models.JSONField(default=dict, blank=True, help_text="Value meanings and sheet choices")
    decisions = models.JSONField(default=dict, blank=True, help_text="Per-row confirmations, edits, and skips")
    result = models.JSONField(default=dict, blank=True, help_text="What the commit created")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    committed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["lab", "status"])]

    def __str__(self):
        return f"{self.filename} ({self.status})"

"""Things that arrive on paper or as a file, read and held for a person to confirm.

Nothing here writes to the colony. A Reading holds what was read and what is proposed; applying
it goes through colony.services like every other change, and what the colony ends up with is
whatever the person confirmed, not what the reader guessed.

Uploaded images are never stored. A cage card or a gel photograph is read, the reading is kept,
and the bytes are dropped: the useful part is the proposal, and a photograph of a bench is not
something this app should be holding on to.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from colony.models import Lab


class Reading(models.Model):
    class Kind(models.TextChoices):
        GENOTYPE_FILE = "genotype_file", "Genotyping results file"
        GEL_PHOTO = "gel_photo", "Photograph of a gel"
        CAGE_CARD = "cage_card", "Photograph of a cage card"

    class Status(models.TextChoices):
        REVIEW = "review", "Waiting for someone to confirm it"
        APPLIED = "applied"
        DISCARDED = "discarded"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="readings")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REVIEW)
    filename = models.CharField(max_length=200, blank=True)
    source = models.CharField(max_length=120, blank=True,
                              help_text="Where it came from, e.g. Transnetyx, a gel, the rack")
    proposal = models.JSONField(default=dict, help_text="What was read, and what it would change")
    result = models.JSONField(default=dict, blank=True, help_text="What applying it actually did")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["lab", "status"])]

    def __str__(self):
        return f"{self.get_kind_display()} ({self.status})"

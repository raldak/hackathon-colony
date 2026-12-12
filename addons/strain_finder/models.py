"""
The wish list: lines somebody wants, with where they would come from and what happened next.

A search result is not a decision. Everything the finder brings back from outside sources is
read-only and uncited until a person puts it here, and the status says plainly whether this lab
has only talked about a line, actually ordered it, or given up on it.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from colony.models import Lab, Stamped


class WishListEntry(Stamped):
    class Status(models.TextChoices):
        WANTED = "wanted", "Wanted"
        REQUESTED = "requested", "Requested from the repository"
        ARRIVED = "arrived", "Arrived"
        DROPPED = "dropped", "Dropped"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="wish_list")
    symbol = models.CharField(max_length=120, help_text="Gene or driver, e.g. Mfn2 or Vil1-cre")
    allele_name = models.CharField(max_length=200, blank=True,
                                   help_text="Allele as the source writes it, e.g. tm1a(EUCOMM)Wtsi")
    mgi_id = models.CharField(max_length=30, blank=True)
    repository = models.CharField(max_length=60, blank=True, help_text="EMMA, KOMP, MMRRC, JAX, ...")
    order_url = models.URLField(blank=True)
    form = models.CharField(max_length=120, blank=True,
                            help_text="What you would receive: live mice, frozen embryos, ES cells")
    why = models.TextField(blank=True, help_text="Why this lab wants it")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WANTED)
    note = models.TextField(blank=True, help_text="What happened: quote, order number, who to chase")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                 related_name="wish_list_entries", null=True, blank=True)

    class Meta:
        verbose_name_plural = "wish list entries"
        ordering = ["status", "symbol", "allele_name"]
        constraints = [models.UniqueConstraint(fields=["lab", "symbol", "allele_name", "repository"],
                                               name="uniq_wish_list_entry")]

    def __str__(self):
        return f"{self.symbol} {self.allele_name}".strip()

"""
Reports people send from the public Help page.

Kept deliberately small. The form asks for what a bug report needs and nothing else: no account,
no required email, no tracking. Whoever reports a problem should not have to hand over anything
about themselves to do it.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from colony.models import Stamped


class BugReport(Stamped):
    class Kind(models.TextChoices):
        BUG = "bug", "Something is broken"
        WRONG = "wrong", "Something is wrong or misleading"
        IDEA = "idea", "An idea or request"
        OTHER = "other", "Something else"

    class Status(models.TextChoices):
        NEW = "new", "New"
        SEEN = "seen", "Seen"
        FIXED = "fixed", "Fixed"
        CLOSED = "closed", "Closed"

    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.BUG)
    summary = models.CharField(max_length=200, help_text="One line: what went wrong")
    detail = models.TextField(blank=True, help_text="What you did, what happened, what you expected")
    page = models.CharField(max_length=200, blank=True, help_text="Where in the app it happened")
    reply_to = models.CharField(max_length=200, blank=True,
                                help_text="Optional. How to reach you, if you want an answer.")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.NEW)
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name="bug_reports",
                                    help_text="Set only when the reporter was signed in")
    note = models.TextField(blank=True, help_text="What was done about it")

    class Meta:
        ordering = ["status", "-created_at"]

    def __str__(self):
        return self.summary

"""Look compounds up ahead of time so the answers are already cached.

A PK lookup takes two to four minutes, because it really does search PubMed and read what it
finds. That is fine when you are planning a study and not fine when someone is watching. Running
this before a demo, or on a schedule for the compounds a lab uses often, puts the answers in the
cache so the screen comes back immediately.

Each compound still costs a full lookup here; this moves the wait, it does not remove it.
"""

from __future__ import annotations

import time

from django.core.management.base import BaseCommand, CommandError

from colony_core import species as species_table

from addons.assistant_core.loop import AssistantError

from ...service import explore


class Command(BaseCommand):
    help = "Look up compounds now so the PK assistant answers them instantly later."

    def add_arguments(self, parser):
        parser.add_argument("compounds", nargs="+", help="e.g. metformin tamoxifen")
        parser.add_argument("--species", default=species_table.DEFAULT.key,
                            help=f"Which species' doses to look for (default {species_table.DEFAULT.key})")
        parser.add_argument("--refresh", action="store_true",
                            help="Look up again even if the answer is already cached")

    def handle(self, *args, **options):
        try:
            species = species_table.get(options["species"])
        except (KeyError, ValueError):
            raise CommandError(f"unknown species {options['species']!r}") from None

        failures = 0
        for compound in options["compounds"]:
            started = time.monotonic()
            self.stdout.write(f"{compound} ({species.name})… ", ending="")
            self.stdout.flush()
            try:
                result = explore(compound, species=species, use_cache=not options["refresh"])
            except AssistantError as exc:
                failures += 1
                self.stdout.write(self.style.ERROR(f"failed: {exc}"))
                continue
            took = time.monotonic() - started
            cached = took < 2
            # Adjacent f-strings concatenate, so keep the two halves apart or "(N sources)"
            # silently attaches to only one branch.
            how = "already cached" if cached else f"cached in {took:.0f}s"
            self.stdout.write(self.style.SUCCESS(
                f"{how} ({len(result.get('sources', {}))} sources)"))

        if failures:
            raise CommandError(f"{failures} compound(s) could not be looked up")

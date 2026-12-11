"""
Template add-on showing the extension points:

1. React to colony events       @subscribe("litter.weaned", ...)
2. Add alert rules              @register class MyRule(Rule)
3. Add API endpoints            colony.api.router.register(...) inside AppConfig.ready()
4. Add your own models          an add-on is a Django app, e.g. a Cryopreservation model with a FK to Mouse

Enable add-ons with COLONY_ADDONS (this one is on by default in config/settings.py).
"""

import json
import logging
import urllib.request
from datetime import timedelta

from django.conf import settings

from colony.events import subscribe
from colony.models import Genotype, Mouse
from colony.rules import Rule, TaskSpec, register
from colony_core.genetics import normalize

log = logging.getLogger(__name__)


@subscribe("genotype.inconsistent", "litter.weaned")
def notify(event):
    """Post selected events to a chat webhook (Slack-style {"text": ...} payload)."""
    detail = event.payload.get("message") or json.dumps(event.payload, default=str)
    text = f"[{event.lab}] {event.kind}: {detail}"
    url = getattr(settings, "COLONY_WEBHOOK_URL", "")
    if not url:
        log.info(text)
        return
    request = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                     headers={"Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=5)  # production: hand this to a task queue


@register
class CohortAgeWindow(Rule):
    """Flag live mice of a target genotype that are inside an experimental age window.

    Configure per lab in Lab.config, for example:
      {"cohort_age_window": {"min_days": 56, "max_days": 70,
                             "genotypes": {"Dele1": "fl/fl", "Tg(CAG-cre/Esr1*)5Amc": "Tg/0"}}}
    """
    key = "cohort_window"

    def evaluate(self, lab, today, policy):
        config = lab.config.get("cohort_age_window")
        if not config:
            return
        wanted = {symbol: normalize(g) for symbol, g in config.get("genotypes", {}).items()}
        mice = (Mouse.objects.filter(lab=lab, status=Mouse.Status.ALIVE,
                                     dob__gte=today - timedelta(days=config["max_days"]),
                                     dob__lte=today - timedelta(days=config["min_days"]))
                .prefetch_related("genotypes__locus"))
        ready = []
        for mouse in mice:
            typed = {g.locus.symbol: g.value for g in mouse.genotypes.all()
                     if g.status != Genotype.Status.PENDING}
            if all(typed.get(symbol) == genotype for symbol, genotype in wanted.items()):
                ready.append(mouse.uid)
        if ready:
            target = "; ".join(f"{s} {g}" for s, g in wanted.items()) or "any genotype"
            yield TaskSpec(key="cohort_window:all", detail=", ".join(ready),
                           title=f"{len(ready)} mice ({target}) are {config['min_days']}-{config['max_days']} d old")

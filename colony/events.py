"""
Domain events.

One append-only table does three jobs:
  * audit trail: who did what, when it was recorded, and when it happened in the colony
  * timelines for a mouse, cage, mating, or litter
  * the extension point add-ons subscribe to

Handlers run after the surrounding transaction commits, so they never see work
that is rolled back, and a failing handler can't break a workflow.

Kinds emitted by colony.services:
  cage.opened  cage.closed  mouse.added  mouse.moved  mouse.exited  mouse.weaned
  mouse.genotyped  genotype.inconsistent  mating.setup  mating.ended  litter.recorded
  litter.weaned  litter.lost  litter.paternity_confirmed  task.completed  task.dismissed
  record.edited  mouse.imported  genotype.pending  mating.sire_added  mating.sire_removed
  import.committed  import.decided  import.discarded (addons.importer)
  experiment.created  experiment.started  experiment.closed  study.assigned  study.excluded
  study.completed  dose.given  sample.collected  sample.stored  sample.used (addons.experiments)

Imported exits (services.import_mouse) emit mouse.exited with payload imported=True and skip
record_exit's checks (cage occupancy, open tasks), because the animal left before the colony
knew about it. Imported weans (record_wean_history) emit litter.weaned with imported=True.

colony.rules subscribes to the workflow kinds in rules.REFRESH_ON and re-syncs
tasks after commit, so a wean or exit clears its task without waiting for the
daily run (turn off with COLONY_REFRESH_TASKS_ON_EVENT=0).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Callable

from django.db import transaction

log = logging.getLogger(__name__)
Handler = Callable[["Event"], None]  # noqa: F821  (Event is imported lazily below)
_subscribers: dict[str, list[Handler]] = defaultdict(list)


def subscribe(*kinds: str) -> Callable[[Handler], Handler]:
    """Decorator: @subscribe("litter.weaned"), or @subscribe("*") for every event."""
    def register(fn: Handler) -> Handler:
        for kind in kinds:
            _subscribers[kind].append(fn)
        return fn
    return register


def unsubscribe(fn: Handler) -> None:
    for handlers in _subscribers.values():
        while fn in handlers:
            handlers.remove(fn)


def emit(kind: str, *, lab, actor=None, effective_date=None, payload=None,
         mouse=None, cage=None, mating=None, litter=None):
    """Record an event and schedule its subscribers to run after commit."""
    from .models import Event  # imported here so add-ons can import this module early

    event = Event.objects.create(
        lab=lab, kind=kind, effective_date=effective_date, payload=payload or {},
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        mouse=mouse, cage=cage, mating=mating, litter=litter,
    )
    for handler in [*_subscribers.get(kind, ()), *_subscribers.get("*", ())]:
        transaction.on_commit(lambda h=handler: _run(h, event))
    return event


def _run(handler: Handler, event) -> None:
    try:
        handler(event)
    except Exception:
        log.exception("event handler %s failed on %s", getattr(handler, "__name__", handler), event.kind)

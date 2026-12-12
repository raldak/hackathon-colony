"""
The colony's dates, in one place.

Everything here is derived, not stored. There is no Event-on-a-calendar model, because a second
record of "this litter weans on the 14th" is a second thing to keep in step with the litter — and
the day it drifts is the day somebody misses a wean. The calendar reads the records and works out
the dates each time, so it cannot disagree with them.

Two kinds of entry, and the difference matters to whoever reads it:

  happened  — a fact. The litter was born on the 16th. Nothing will change it.
  expected  — arithmetic on a policy number. A plug on the 1st means pups around the 20th, give
              or take, because gestation is 19 to 21 days and the policy holds one figure.

They are tagged, and the frontend shows expected dates differently, because treating a prediction
as an appointment is how people end up waiting at a cage on the wrong morning.

Dates only, no times. Husbandry runs on days.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta

from colony_core.policy import ColonyPolicy

from .models import Litter, Mating, Mouse, Protocol, Task

MAX_SPAN_DAYS = 400     # one request cannot ask for a decade


@dataclass(frozen=True)
class Entry:
    on: str              # ISO date
    kind: str            # birth, wean_due, mating_set_up, litter_expected, protocol_expiry, task
    certainty: str       # "happened" or "expected"
    title: str
    cage: str = ""
    detail: str = ""
    task: int | None = None
    priority: int | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _policy(lab) -> ColonyPolicy:
    return ColonyPolicy.from_overrides((lab.config or {}).get("policy"))


def _in(day: date | None, start: date, end: date) -> bool:
    return day is not None and start <= day <= end


def entries(lab, start: date, end: date) -> list[dict]:
    """Every dated thing between start and end, soonest first."""
    if end < start:
        raise ValueError("end is before start")
    if (end - start).days > MAX_SPAN_DAYS:
        raise ValueError(f"ask for at most {MAX_SPAN_DAYS} days at a time")

    policy = _policy(lab)
    found: list[Entry] = []

    # Litters the task list already covers. The daily rules raise a wean task with its own due
    # date, and printing the arithmetic beside the task puts the same job on the calendar twice —
    # which reads as two jobs. The task wins, because it is the one you can tick off.
    tasked_litters = set(Task.objects.filter(lab=lab, status=Task.Status.OPEN, rule="wean",
                                             litter__isnull=False)
                         .values_list("litter_id", flat=True))

    # Litters: the birth that happened, and the wean that follows from it.
    for litter in (Litter.objects.filter(lab=lab, birth_date__isnull=False)
                   .select_related("mating__cage")):
        cage = litter.mating.cage.barcode if litter.mating_id and litter.mating.cage_id else ""
        if _in(litter.birth_date, start, end):
            found.append(Entry(
                on=litter.birth_date.isoformat(), kind="birth", certainty="happened",
                title=f"Litter {litter.code} born", cage=cage,
                detail=f"{litter.born_alive} born alive"))
        if litter.status == Litter.Status.NURSING and litter.pk not in tasked_litters:
            due = litter.birth_date + timedelta(days=policy.wean_age_days)
            if _in(due, start, end):
                found.append(Entry(
                    on=due.isoformat(), kind="wean_due", certainty="expected",
                    title=f"Wean litter {litter.code}", cage=cage,
                    detail=f"P{policy.wean_age_days}; IACUC limit P{policy.wean_latest_age_days}"))

    # Matings: when they were set up, and — for a timed mating — when pups are expected.
    for mating in Mating.objects.filter(lab=lab).select_related("cage"):
        cage = mating.cage.barcode if mating.cage_id else ""
        if _in(mating.setup_date, start, end):
            found.append(Entry(
                on=mating.setup_date.isoformat(), kind="mating_set_up", certainty="happened",
                title=f"Mating {mating.code} set up", cage=cage, detail=mating.purpose))
        if mating.plug_date and mating.status == Mating.Status.ACTIVE:
            expected = mating.plug_date + timedelta(days=policy.gestation_days)
            if _in(expected, start, end):
                found.append(Entry(
                    on=expected.isoformat(), kind="litter_expected", certainty="expected",
                    title=f"Litter expected from {mating.code}", cage=cage,
                    detail=f"E{policy.gestation_days} from the plug on {mating.plug_date}"))

    # Protocols: an expiry is a hard date and everything under it stops.
    for protocol in Protocol.objects.filter(lab=lab, expires_on__isnull=False):
        if _in(protocol.expires_on, start, end):
            found.append(Entry(
                on=protocol.expires_on.isoformat(), kind="protocol_expiry", certainty="happened",
                title=f"Protocol {protocol.number} expires",
                detail="Animals cannot be held under it after this date"))

    # Open tasks that carry a date of their own.
    for task in (Task.objects.filter(lab=lab, status=Task.Status.OPEN, due_on__isnull=False)
                 .select_related("cage")):
        if _in(task.due_on, start, end):
            found.append(Entry(
                on=task.due_on.isoformat(), kind="task", certainty="expected",
                title=task.title, cage=task.cage.barcode if task.cage_id else "",
                task=task.pk, priority=task.priority))

    found.sort(key=lambda entry: (entry.on, -(entry.priority or 0), entry.title))
    return [entry.as_dict() for entry in found]


def due_soon(lab, today: date, within_days: int = 3) -> list[dict]:
    """What a person should be told about now, without opening anything.

    Deliberately narrow: overdue and the next few days. A reminder list that includes everything
    for the month is one people stop reading, and then they miss the wean that was in it.
    """
    rows = (Task.objects.filter(lab=lab, status=Task.Status.OPEN, due_on__isnull=False,
                                due_on__lte=today + timedelta(days=within_days))
            .select_related("cage").order_by("due_on", "-priority", "pk"))
    return [{
        "task": task.pk,
        "title": task.title,
        "due_on": task.due_on.isoformat(),
        "overdue_days": max(0, (today - task.due_on).days),
        "priority": task.priority,
        "cage": task.cage.barcode if task.cage_id else "",
        "assigned_to": task.assigned_to.get_username() if task.assigned_to_id else None,
    } for task in rows]

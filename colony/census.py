"""
Census and per diem.

Most vivaria bill per cage per day while the cage is open, whatever is in it.
If your facility bills differently (per mouse, by cage type, excluding the close
day), change billable_days() in colony_core.policy or the rate lookup below.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Count, Q

from colony_core.policy import billable_days

from .models import Cage, Lab, Litter, Mating, Mouse


def cage_census(lab: Lab, start: date, end: date) -> dict:
    """Billable cage-days and charges in [start, end], per cage and per cost center."""
    if end < start:
        raise ValueError("end is before start")
    fallback = Decimal(str(lab.policy.per_diem_rate))
    cages = (Cage.objects.filter(lab=lab, opened_on__lte=end)
             .filter(Q(closed_on__isnull=True) | Q(closed_on__gte=start))
             .select_related("rack__room").order_by("barcode"))
    rows = []
    by_center: dict[str, dict] = defaultdict(lambda: {"cage_days": 0, "charge": Decimal("0")})
    for cage in cages:
        cage_days = billable_days(cage.opened_on, cage.closed_on, start, end)
        room = cage.rack.room if cage.rack else None
        rate = room.per_diem_rate if room is not None and room.per_diem_rate is not None else fallback
        charge = rate * cage_days
        center = cage.cost_center or "(unassigned)"
        rows.append({"cage": cage.barcode, "kind": cage.kind, "room": str(room) if room else None,
                     "cost_center": center, "cage_days": cage_days, "rate": str(rate), "charge": str(charge)})
        by_center[center]["cage_days"] += cage_days
        by_center[center]["charge"] += charge
    return {
        "start": start.isoformat(), "end": end.isoformat(), "cages": rows,
        "by_cost_center": {center: {"cage_days": v["cage_days"], "charge": str(v["charge"])}
                           for center, v in sorted(by_center.items())},
        "total_cage_days": sum(r["cage_days"] for r in rows),
        "total_charge": str(sum((v["charge"] for v in by_center.values()), Decimal("0"))),
    }


def colony_snapshot(lab: Lab) -> dict:
    """Headline counts for a dashboard."""
    alive = Mouse.objects.filter(lab=lab, status=Mouse.Status.ALIVE)

    def tally(field: str) -> dict:
        return {str(value or "(none)"): n for value, n in alive.values_list(field).annotate(n=Count("id")).order_by()}

    return {
        "mice_alive": alive.count(),
        "by_strain": tally("strain__name"),
        "by_sex": tally("sex"),
        "active_cages": Cage.objects.filter(lab=lab, status=Cage.Status.ACTIVE).count(),
        "active_matings": Mating.objects.filter(lab=lab, status=Mating.Status.ACTIVE).count(),
        "nursing_litters": Litter.objects.filter(lab=lab, status=Litter.Status.NURSING).count(),
    }

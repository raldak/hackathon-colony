"""
The one screen everybody looks at: how many animals, in how many cages, what is due this week,
and which cages need a person.

Two rules hold this file together.

Every threshold comes from the lab's own ColonyPolicy, never from a number invented here. The
age bands are the policy's own boundaries — weaning age, minimum breeding age, retirement age —
so a lab that weans at P24 sees bands that move with it. A cage's limit is its own
max_occupancy, and only when that is blank does the lab's max_adults_per_cage stand in.

"At risk" is not a new judgement. It is the set of cages the daily rules have already raised an
urgent or high task against — crowding, overlapping litters, an overdue wean. Inventing a second
definition here would give two screens that disagree about the same cage, which is how people
stop trusting both.

Read-only throughout: this module runs queries and returns dictionaries. Nothing here writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from django.db.models import Count, Q

from colony_core.policy import ColonyPolicy, wean_stage

from .models import Cage, Lab, Litter, Mating, Mouse, Task

WEAN_HORIZON_DAYS = 7      # "this week" on the wean list
AT_RISK_PRIORITIES = (Task.Priority.HIGH, Task.Priority.URGENT)


def policy_for(lab: Lab) -> ColonyPolicy:
    return ColonyPolicy.from_overrides((lab.config or {}).get("policy"))


@dataclass(frozen=True)
class Band:
    """One age band, with the policy boundary that opens it."""
    key: str
    label: str
    from_days: int
    to_days: int | None   # exclusive; None = no upper bound

    def holds(self, age_days: int) -> bool:
        return age_days >= self.from_days and (self.to_days is None or age_days < self.to_days)


def age_bands(policy: ColonyPolicy) -> list[Band]:
    """The bands, derived from policy rather than chosen here.

    Retirement age differs by sex in the policy; the band boundary uses the female figure, which
    is the earlier of the two, so "aged" never under-reports an animal that is past retiring.
    """
    return [
        Band("preweaning", f"Pre-weaning (under P{policy.wean_age_days})", 0, policy.wean_age_days),
        Band("weanling", f"Weanling (P{policy.wean_age_days}–P{policy.min_breeding_age_days - 1})",
             policy.wean_age_days, policy.min_breeding_age_days),
        Band("adult", f"Adult (P{policy.min_breeding_age_days}–P{policy.female_retire_age_days - 1})",
             policy.min_breeding_age_days, policy.female_retire_age_days),
        Band("aged", f"Aged (P{policy.female_retire_age_days} and over)",
             policy.female_retire_age_days, None),
    ]


def _tally_by_age(alive, today: date, policy: ColonyPolicy) -> list[dict]:
    """Count living animals into the policy's bands, per sex.

    An animal with no date of birth cannot be placed in a band. It is counted under "unknown"
    rather than guessed into one, because a colony that has just imported a spreadsheet is
    mostly animals whose age nobody recorded, and silently calling them adults would be a lie
    the chart tells confidently.
    """
    bands = age_bands(policy)
    rows = {band.key: {"key": band.key, "label": band.label, "M": 0, "F": 0, "U": 0, "n": 0}
            for band in bands}
    rows["unknown"] = {"key": "unknown", "label": "Age not recorded", "M": 0, "F": 0, "U": 0, "n": 0}

    for dob, sex, n in alive.values_list("dob", "sex").annotate(n=Count("id")).order_by():
        sex_key = sex if sex in ("M", "F") else "U"
        if dob is None:
            row = rows["unknown"]
        else:
            age = (today - dob).days
            band = next((b for b in bands if b.holds(age)), None)
            row = rows[band.key] if band else rows["unknown"]
        row[sex_key] += n
        row["n"] += n

    return [rows[band.key] for band in bands] + ([rows["unknown"]] if rows["unknown"]["n"] else [])


def _tally(alive, field: str) -> list[dict]:
    """Counts for one field, biggest first, with a stable tiebreak so the order never jitters."""
    rows = [{"label": str(value or "(not recorded)"), "n": n}
            for value, n in alive.values_list(field).annotate(n=Count("id")).order_by()]
    return sorted(rows, key=lambda row: (-row["n"], row["label"]))


def _cage_use(lab: Lab, policy: ColonyPolicy) -> dict:
    """How full the racks are, counting only living animals.

    Occupancy is reported against each cage's own limit. A cage over its limit is not quietly
    clamped to 100%: it is counted as over, because that is the thing a lab manager needs to see.
    """
    cages = (Cage.objects.filter(lab=lab, status=Cage.Status.ACTIVE)
             .annotate(n=Count("mice", filter=Q(mice__status=Mouse.Status.ALIVE)))
             .values_list("max_occupancy", "n"))

    empty = at_limit = over = 0
    housed = places = 0
    spread: dict[int, int] = {}
    for max_occupancy, n in cages:
        limit = max_occupancy or policy.max_adults_per_cage
        housed += n
        places += limit
        spread[n] = spread.get(n, 0) + 1
        if n == 0:
            empty += 1
        elif n > limit:
            over += 1
        elif n == limit:
            at_limit += 1

    return {
        "cages": sum(spread.values()),
        "empty": empty,
        "at_limit": at_limit,
        "over_limit": over,
        "housed": housed,
        "places": places,
        "default_limit": policy.max_adults_per_cage,
        "occupancy": [{"label": f"{n} animal{'' if n == 1 else 's'}", "animals": n, "n": count}
                      for n, count in sorted(spread.items())],
    }


def _wean_list(lab: Lab, today: date, policy: ColonyPolicy) -> list[dict]:
    """Litters at or approaching weaning, soonest first.

    The stage words come from colony_core.policy.wean_stage, the same function the daily rules
    use, so this list and the task list can never disagree about whether a litter is overdue.
    """
    horizon = today + timedelta(days=WEAN_HORIZON_DAYS)
    litters = (Litter.objects.filter(lab=lab, status=Litter.Status.NURSING, birth_date__isnull=False)
               .select_related("mating__cage"))

    rows = []
    for litter in litters:
        stage = wean_stage(litter.birth_date, today, policy)
        if stage is None:
            continue
        due = litter.birth_date + timedelta(days=policy.wean_age_days)
        if due > horizon and stage == "upcoming":
            continue
        cage = litter.mating.cage if litter.mating_id else None
        rows.append({
            "litter": litter.pk,
            "cage": cage.barcode if cage else "",
            "cage_id": cage.pk if cage else None,
            "birth_date": litter.birth_date.isoformat(),
            "age_days": (today - litter.birth_date).days,
            "pups": litter.pups.count(),
            "due_on": due.isoformat(),
            "stage": stage,
        })
    return sorted(rows, key=lambda row: (row["due_on"], row["cage"]))


def _at_risk(lab: Lab) -> list[dict]:
    """Cages the daily rules have flagged, worst first.

    One entry per cage, carrying every open high or urgent task against it, so a cage that is
    both crowded and holding two unweaned litters appears once with both reasons rather than
    twice with one each.
    """
    tasks = (Task.objects.filter(lab=lab, status=Task.Status.OPEN, cage__isnull=False,
                                 priority__in=AT_RISK_PRIORITIES)
             .select_related("cage").order_by("-priority", "due_on", "pk"))

    by_cage: dict[int, dict] = {}
    for task in tasks:
        row = by_cage.setdefault(task.cage_id, {
            "cage": task.cage.barcode,
            "cage_id": task.cage_id,
            "priority": task.priority,
            "reasons": [],
        })
        row["priority"] = max(row["priority"], task.priority)
        row["reasons"].append({"task": task.pk, "title": task.title, "priority": task.priority})
    return sorted(by_cage.values(), key=lambda row: (-row["priority"], row["cage"]))


def overview(lab: Lab, today: date) -> dict:
    """Everything the dashboard shows, in one query pass."""
    policy = policy_for(lab)
    alive = Mouse.objects.filter(lab=lab, status=Mouse.Status.ALIVE)

    return {
        "as_of": today.isoformat(),
        "policy": {"wean_age_days": policy.wean_age_days,
                   "wean_latest_age_days": policy.wean_latest_age_days,
                   "min_breeding_age_days": policy.min_breeding_age_days,
                   "female_retire_age_days": policy.female_retire_age_days,
                   "max_adults_per_cage": policy.max_adults_per_cage},
        "totals": {
            "mice_alive": alive.count(),
            "active_cages": Cage.objects.filter(lab=lab, status=Cage.Status.ACTIVE).count(),
            "active_matings": Mating.objects.filter(lab=lab, status=Mating.Status.ACTIVE).count(),
            "nursing_litters": Litter.objects.filter(lab=lab, status=Litter.Status.NURSING).count(),
            "open_tasks": Task.objects.filter(lab=lab, status=Task.Status.OPEN).count(),
        },
        "by_age": _tally_by_age(alive, today, policy),
        "by_sex": _tally(alive, "sex"),
        "by_strain": _tally(alive, "strain__name"),
        "cages": _cage_use(lab, policy),
        "weaning": _wean_list(lab, today, policy),
        "at_risk": _at_risk(lab),
    }

"""
Building a cohort: find the animals that may be used, then split them between groups fairly.

Two rules shape everything here:

* **Reproducible.** Randomization runs from a seed that is written onto the experiment. Given the
  same animals, groups and seed, the same split comes out again, so the method section can be
  written honestly and a reviewer can check it.
* **Balanced before random.** Animals are stratified first (by sex, litter, cage) and randomized
  inside each stratum, so one group doesn't end up with all the males or all of one litter.
  Weight, being continuous, is blocked instead: animals are ranked and dealt out of small blocks,
  which keeps group mean weights close without making the split predictable.

Nothing here writes. `plan_cohort` returns a proposal; a person confirms it and
`services.assign_mouse` does the writing (CLAUDE.md rule 9).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from colony.events import emit
from colony.models import Mouse

from .models import Assignment, Experiment, Group
from .services import StudyError, assign_mouse, eligibility_problems

BALANCE_KEYS = ("sex", "litter", "cage")


@dataclass
class Candidate:
    """One animal considered for a study, and why it can or can't be used."""
    mouse: Mouse
    problems: list[str] = field(default_factory=list)
    weight_g: float | None = None

    @property
    def eligible(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict:
        mouse = self.mouse
        return {"mouse": mouse.pk, "uid": mouse.uid, "sex": mouse.sex,
                "dob": mouse.dob.isoformat() if mouse.dob else None,
                "age_days": mouse.age_days(), "cage": mouse.cage.barcode if mouse.cage_id else None,
                "litter": mouse.litter_id, "strain": mouse.strain.name if mouse.strain_id else None,
                "genotypes": mouse.genotype_map(), "weight_g": self.weight_g,
                "eligible": self.eligible, "problems": self.problems}


def _latest_weights(mice: list[Mouse]) -> dict[int, float]:
    """The most recent recorded weight per animal, for weight-balanced blocking."""
    from colony.models import Observation

    weights: dict[int, float] = {}
    rows = (Observation.objects.filter(mouse__in=mice, kind=Observation.Kind.WEIGHT,
                                       value__isnull=False)
            .order_by("mouse_id", "-observed_on", "-pk"))
    for row in rows:
        weights.setdefault(row.mouse_id, row.value)
    return weights


def find_candidates(experiment: Experiment, *, strain=None, genotype: dict[str, str] | None = None,
                    sex: str = "", min_age_days: int | None = None, max_age_days: int | None = None,
                    on=None) -> list[Candidate]:
    """Living animals matching the filters, each marked eligible or with the reasons it isn't.

    An animal that is alive and matches but can't be used (a breeder, one already on another
    study, one on the wrong protocol) comes back with its reason rather than being hidden: "why
    isn't my mouse in the list?" is the first question anyone asks. Animals that have left the
    colony are not searched at all.
    """
    on = on or experiment.starts_on
    mice = (Mouse.objects.filter(lab=experiment.lab, status=Mouse.Status.ALIVE)
            .select_related("cage", "strain").prefetch_related("genotypes__locus"))
    if strain is not None:
        mice = mice.filter(strain=strain)
    if sex:
        mice = mice.filter(sex=sex)
    if on is not None:
        if min_age_days is not None:
            mice = mice.filter(dob__lte=on - _days(min_age_days))
        if max_age_days is not None:
            mice = mice.filter(dob__gte=on - _days(max_age_days))

    mice = list(mice.order_by("uid"))
    if genotype:
        wanted = {locus: str(value) for locus, value in genotype.items()}
        mice = [m for m in mice if all(m.genotype_map().get(locus) == value
                                       for locus, value in wanted.items())]
    weights = _latest_weights(mice)
    return [Candidate(mouse=m, problems=eligibility_problems(m, experiment, on=on),
                      weight_g=weights.get(m.pk)) for m in mice]


def _days(n: int):
    from datetime import timedelta
    return timedelta(days=n)


def _stratum(candidate: Candidate, balance_by: tuple[str, ...]) -> tuple:
    """The bucket an animal randomizes inside: same sex, same litter, same cage, as asked."""
    mouse = candidate.mouse
    values = {"sex": mouse.sex, "litter": mouse.litter_id, "cage": mouse.cage_id}
    return tuple(values[key] for key in balance_by if key in values)


def _deal(ordered: list[Candidate], groups: list[Group], capacity: dict[int, int],
          rng: random.Random) -> dict[int, list[Candidate]]:
    """Deal animals round-robin into groups that still have room, starting at a random group.

    Starting point is randomized so the first group isn't systematically favoured when the
    numbers don't divide evenly.
    """
    picks: dict[int, list[Candidate]] = {g.pk: [] for g in groups}
    if not groups:
        return picks
    index = rng.randrange(len(groups))
    for candidate in ordered:
        for _ in range(len(groups)):
            group = groups[index % len(groups)]
            index += 1
            if capacity[group.pk] > 0:
                picks[group.pk].append(candidate)
                capacity[group.pk] -= 1
                break
        else:
            break                                   # every group is full
    return picks


def _order_within_stratum(members: list[Candidate], group_count: int, rng: random.Random,
                          by_weight: bool) -> list[Candidate]:
    """Shuffle a stratum, or rank-and-block it when balancing on weight."""
    if not by_weight or any(c.weight_g is None for c in members):
        shuffled = list(members)
        rng.shuffle(shuffled)
        return shuffled
    # Blocked by weight: rank, cut into blocks the size of the group count, shuffle inside each
    # block. Each block contributes one animal to each group, so group mean weights stay close.
    ranked = sorted(members, key=lambda c: c.weight_g)
    ordered: list[Candidate] = []
    for start in range(0, len(ranked), max(group_count, 1)):
        block = ranked[start:start + max(group_count, 1)]
        rng.shuffle(block)
        ordered.extend(block)
    return ordered


def plan_cohort(experiment: Experiment, candidates: list[Candidate], *, seed: str,
                balance_by: tuple[str, ...] = ("sex",), per_group: int | None = None,
                by_weight: bool = False) -> dict:
    """Propose a split of these animals between the study's groups. Writes nothing.

    Ineligible candidates are dropped here, not silently: they come back under `not_used`.
    """
    groups = list(experiment.groups.all())
    if not groups:
        raise ValueError(f"{experiment.code} has no groups to randomize into")
    balance_by = tuple(key for key in balance_by if key in BALANCE_KEYS)

    eligible = [c for c in candidates if c.eligible]
    rng = random.Random(f"{experiment.code}:{seed}")

    taken = {g.pk: g.assignments.filter(status=Assignment.Status.ASSIGNED).count() for g in groups}
    capacity = {}
    for group in groups:
        want = per_group if per_group is not None else (group.target_n or 0)
        capacity[group.pk] = max(want - taken[group.pk], 0) if want else len(eligible)

    picks: dict[int, list[Candidate]] = {g.pk: [] for g in groups}
    strata: dict[tuple, list[Candidate]] = {}
    for candidate in eligible:
        strata.setdefault(_stratum(candidate, balance_by), []).append(candidate)

    for key in sorted(strata, key=lambda k: [str(part) for part in k]):
        ordered = _order_within_stratum(strata[key], len(groups), rng, by_weight)
        for group_pk, chosen in _deal(ordered, groups, capacity, rng).items():
            picks[group_pk].extend(chosen)

    assigned = {c.mouse.pk for members in picks.values() for c in members}
    by_pk = {g.pk: g for g in groups}
    return {
        "experiment": experiment.code,
        "seed": seed,
        "balance_by": list(balance_by) + (["weight"] if by_weight else []),
        "groups": [{
            "group": group_pk,
            "name": by_pk[group_pk].name,
            "label": by_pk[group_pk].label,
            "already_assigned": taken[group_pk],
            "mice": [c.as_dict() for c in members],
            "mean_weight_g": _mean([c.weight_g for c in members]),
        } for group_pk, members in picks.items()],
        "not_used": [c.as_dict() for c in candidates
                     if c.mouse.pk not in assigned],
        "warnings": _plan_warnings(picks, by_pk, balance_by, per_group),
    }


def _mean(values: list[float | None]) -> float | None:
    numbers = [v for v in values if v is not None]
    return round(sum(numbers) / len(numbers), 2) if numbers else None


def _plan_warnings(picks: dict[int, list[Candidate]], by_pk: dict[int, Group],
                   balance_by: tuple[str, ...], per_group: int | None = None) -> list[str]:
    """Say plainly where the split is weak, rather than letting it look tidier than it is."""
    warnings = []
    sizes = {by_pk[pk].name: len(members) for pk, members in picks.items()}
    if sizes and min(sizes.values()) != max(sizes.values()):
        warnings.append("groups are uneven: " + ", ".join(f"{n} n={s}" for n, s in sizes.items()))
    for pk, members in picks.items():
        group = by_pk[pk]
        # What was asked for this run wins over the group's stored plan: asking for 4 and
        # getting 3 has to be said out loud, or a short cohort looks deliberate.
        wanted = per_group if per_group is not None else group.target_n
        if wanted and len(members) < wanted:
            warnings.append(f"{group.name} is short: {len(members)} of {wanted} wanted")
        if len(members) == 1:
            warnings.append(f"{group.name} has a single animal; no within-group variance")
    if "sex" not in balance_by:
        sexes = {c.mouse.sex for members in picks.values() for c in members}
        if len(sexes) > 1:
            warnings.append("both sexes are in this cohort but the split was not balanced by sex")
    return warnings


@transaction.atomic
def commit_cohort(experiment: Experiment, plan: dict, *, actor=None) -> list[Assignment]:
    """Write a confirmed plan: one assignment per animal, and the seed onto the experiment.

    The seed is recorded because a split nobody can reproduce is not a randomization.
    """
    seed = str(plan.get("seed") or "").strip()
    if not seed:
        raise StudyError("a cohort needs the seed it was randomized with")

    experiment = Experiment.objects.select_for_update().get(pk=experiment.pk)
    groups = {g.pk: g for g in experiment.groups.all()}
    mice = {m.pk: m for m in Mouse.objects.filter(
        pk__in=[row["mouse"] for entry in plan.get("groups", []) for row in entry.get("mice", [])])}

    created = []
    for entry in plan.get("groups", []):
        group = groups.get(entry.get("group"))
        if group is None:
            raise StudyError("that plan names a group which is not in this study")
        for row in entry.get("mice", []):
            mouse = mice.get(row.get("mouse"))
            if mouse is None:
                raise StudyError(f"animal {row.get('uid') or row.get('mouse')} is no longer available")
            created.append(assign_mouse(experiment, group, mouse, actor=actor,
                                        animal_label=row.get("animal_label", ""),
                                        baseline_weight_g=row.get("weight_g")))

    experiment.randomization_seed = seed[:40]
    experiment.randomized_on = timezone.now()
    experiment.save(update_fields=["randomization_seed", "randomized_on", "updated_at"])
    emit("cohort.built", lab=experiment.lab, actor=actor,
         payload={"experiment": experiment.code, "seed": experiment.randomization_seed,
                  "balance_by": plan.get("balance_by", []), "animals": len(created)})
    return created

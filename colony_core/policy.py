"""
Husbandry and IACUC rules as data.

Every number here is a typical default, not a regulation. Set them to your
institution's SOPs per lab (Lab.config["policy"]) without touching code.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from datetime import date

from .genetics import FEMALE, MALE

__all__ = ["ColonyPolicy", "MALE", "FEMALE", "wean_stage", "embryonic_day", "breeder_problems",
           "split_into_cages", "billable_days"]


@dataclass(frozen=True)
class ColonyPolicy:
    gestation_days: int = 19              # mouse gestation runs ~19-21 d
    wean_age_days: int = 21
    wean_latest_age_days: int = 28        # many IACUCs require weaning by P28
    wean_reminder_lead_days: int = 3
    min_breeding_age_days: int = 42       # ~6 weeks
    female_retire_age_days: int = 240     # ~8 months; litter size falls with age
    male_retire_age_days: int = 365
    nonproductive_after_days: int = 60    # no litter since pairing or the last litter
    max_adults_per_cage: int = 5          # standard shoebox cage
    genotype_due_days: int = 14           # pending genotype -> overdue
    protocol_expiry_warning_days: int = 60
    protocol_usage_warning_fraction: float = 0.9
    weaned_per_litter: float = 6.0        # planning default; strains can override
    per_diem_rate: float = 0.0            # fallback when a room has no rate

    @classmethod
    def from_overrides(cls, overrides: dict | None) -> ColonyPolicy:
        if not overrides:
            return cls()
        unknown = set(overrides) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown policy keys: {sorted(unknown)}")
        return replace(cls(), **overrides)

    def as_dict(self) -> dict:
        return asdict(self)


def wean_stage(birth_date: date, today: date, policy: ColonyPolicy) -> str | None:
    """None (too young to flag), 'upcoming', 'due', or 'overdue'."""
    age = (today - birth_date).days
    if age > policy.wean_latest_age_days:
        return "overdue"
    if age >= policy.wean_age_days:
        return "due"
    if age >= policy.wean_age_days - policy.wean_reminder_lead_days:
        return "upcoming"
    return None


def embryonic_day(plug_date: date, on: date) -> float:
    """Timed matings: noon of the plug day is E0.5."""
    return (on - plug_date).days + 0.5


def breeder_problems(*, sex: str, required_sex: str, alive: bool, dob: date | None, on: date,
                     in_active_mating: bool, policy: ColonyPolicy) -> list[str]:
    """Reasons a mouse can't join a mating; an empty list means eligible."""
    problems = []
    if not alive:
        problems.append("not alive")
    if sex != required_sex:
        problems.append(f"sex is {sex}, need {required_sex}")
    if dob is not None and (on - dob).days < policy.min_breeding_age_days:
        problems.append(f"{(on - dob).days} d old; minimum breeding age is {policy.min_breeding_age_days} d")
    if in_active_mating:
        problems.append("already in an active mating")
    return problems


def split_into_cages(count: int, capacity: int) -> list[int]:
    """Even groups no larger than capacity: 6 at max 5 -> [3, 3], so no one is housed alone."""
    if count <= 0:
        return []
    if capacity <= 0:
        raise ValueError("capacity must be positive")
    groups = -(-count // capacity)
    base, extra = divmod(count, groups)
    return [base + 1] * extra + [base] * (groups - extra)


def billable_days(opened: date, closed: date | None, start: date, end: date) -> int:
    """Cage-days inside [start, end], counting both the open and the close day."""
    first, last = max(opened, start), min(closed or end, end)
    return max(0, (last - first).days + 1)

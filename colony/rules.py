"""
Alert engine.

A Rule looks at the colony and describes conditions that need a person.
run_rules() syncs those descriptions into Task rows: new conditions open tasks,
changed ones are refreshed, cleared ones close themselves, and dismissed tasks
stay quiet until their snooze ends.

Schedule `python manage.py run_rules` daily (cron, Celery beat, systemd timer).
Add-ons contribute rules with the @register decorator.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable

from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from colony_core.policy import ColonyPolicy, wean_stage

from .models import Cage, Genotype, Lab, Litter, Mating, MatingMember, Mouse, Protocol, Task

log = logging.getLogger(__name__)
P = Task.Priority
ALIVE = Mouse.Status.ALIVE
LINKS = ("mouse", "cage", "mating", "litter")


@dataclass
class TaskSpec:
    key: str
    title: str
    priority: int = P.NORMAL
    due_on: date | None = None
    detail: str = ""
    mouse: Mouse | None = None
    cage: Cage | None = None
    mating: Mating | None = None
    litter: Litter | None = None


class Rule:
    key = ""

    def evaluate(self, lab: Lab, today: date, policy: ColonyPolicy) -> Iterable[TaskSpec]:
        raise NotImplementedError


RULES: dict[str, Rule] = {}


def register(cls: type[Rule]) -> type[Rule]:
    if not cls.key:
        raise ValueError(f"{cls.__name__} needs a key")
    RULES[cls.key] = cls()
    return cls


# ── built-in rules ──────────────────────────────────────────────────────────

@register
class WeanDue(Rule):
    key = "wean"
    LEVEL = {"upcoming": P.NORMAL, "due": P.HIGH, "overdue": P.URGENT}

    def evaluate(self, lab, today, policy):
        oldest_birth = today - timedelta(days=policy.wean_age_days - policy.wean_reminder_lead_days)
        litters = Litter.objects.filter(lab=lab, status=Litter.Status.NURSING, birth_date__lte=oldest_birth)
        for litter in litters.select_related("mating__cage"):
            stage = wean_stage(litter.birth_date, today, policy)
            if stage is None:
                continue
            cage = litter.mating.cage
            yield TaskSpec(
                key=f"wean:{litter.pk}", priority=self.LEVEL[stage],
                title=f"Wean litter {litter} in cage {cage} (P{(today - litter.birth_date).days}, {stage})",
                due_on=litter.birth_date + timedelta(days=policy.wean_age_days),
                litter=litter, cage=cage, mating=litter.mating)


@register
class OverlappingLitters(Rule):
    """Postpartum estrus lets a dam deliver again ~3 weeks after her last litter.
    Two unweaned litters in one cage is a density problem under most IACUC policies."""
    key = "overlap"

    def evaluate(self, lab, today, policy):
        rows = (Litter.objects.filter(lab=lab, status=Litter.Status.NURSING)
                .values("mating__cage").annotate(n=Count("id")).filter(n__gte=2))
        for row in rows:
            cage = Cage.objects.get(pk=row["mating__cage"])
            yield TaskSpec(key=f"overlap:{cage.pk}", priority=P.HIGH, cage=cage,
                           title=f"Cage {cage} has {row['n']} unweaned litters; wean the older one")


@register
class Overcrowded(Rule):
    key = "crowded"

    def evaluate(self, lab, today, policy):
        cages = (Cage.objects.filter(lab=lab, status=Cage.Status.ACTIVE)
                 .annotate(n=Count("mice", filter=Q(mice__status=ALIVE))))
        for cage in cages:
            limit = cage.max_occupancy or policy.max_adults_per_cage
            if cage.n > limit:
                yield TaskSpec(key=f"crowded:{cage.pk}", priority=P.URGENT, cage=cage,
                               title=f"Cage {cage} holds {cage.n} adults (max {limit})")


@register
class EmptyCage(Rule):
    """Open cages keep accruing per diem even when nobody lives in them."""
    key = "empty"

    def evaluate(self, lab, today, policy):
        cages = (Cage.objects.filter(lab=lab, status=Cage.Status.ACTIVE)
                 .annotate(n=Count("mice", filter=Q(mice__status=ALIVE))).filter(n=0)
                 .exclude(matings__status=Mating.Status.ACTIVE))
        for cage in cages:
            yield TaskSpec(key=f"empty:{cage.pk}", cage=cage,
                           title=f"Cage {cage} is empty; close it to stop per diem")


@register
class NonProductiveMating(Rule):
    key = "idle"

    def evaluate(self, lab, today, policy):
        matings = (Mating.objects.filter(lab=lab, status=Mating.Status.ACTIVE)
                   .annotate(last_birth=Max("litters__birth_date")).select_related("cage"))
        for mating in matings:
            idle = (today - (mating.last_birth or mating.setup_date)).days
            if idle >= policy.nonproductive_after_days:
                since = "since its last litter" if mating.last_birth else "since pairing"
                yield TaskSpec(key=f"idle:{mating.pk}", mating=mating, cage=mating.cage,
                               title=f"Mating {mating} (cage {mating.cage}): no litter in {idle} d {since}")


@register
class BreederAge(Rule):
    key = "retire"

    def evaluate(self, lab, today, policy):
        members = (MatingMember.objects
                   .filter(mating__lab=lab, mating__status=Mating.Status.ACTIVE, left_on__isnull=True,
                           mouse__dob__isnull=False)
                   .select_related("mouse", "mating__cage"))
        for member in members:
            limit = policy.female_retire_age_days if member.role == MatingMember.Role.DAM \
                else policy.male_retire_age_days
            age = (today - member.mouse.dob).days
            if age >= limit:
                yield TaskSpec(key=f"retire:{member.mouse_id}", priority=P.LOW, mouse=member.mouse,
                               mating=member.mating, cage=member.mating.cage,
                               title=f"Breeder {member.mouse} is {age // 7} weeks old; plan a replacement")


@register
class GenotypingDue(Rule):
    """One task per litter (or per founder) with pending genotypes."""
    key = "genotype"

    def evaluate(self, lab, today, policy):
        pending = (Genotype.objects
                   .filter(mouse__lab=lab, mouse__status=ALIVE, status=Genotype.Status.PENDING)
                   .select_related("mouse__litter", "mouse__cage", "locus"))
        groups: dict[str, dict] = {}
        for row in pending:
            mouse = row.mouse
            group_key = f"litter-{mouse.litter_id}" if mouse.litter_id else f"mouse-{mouse.pk}"
            group = groups.setdefault(group_key, {
                "mice": set(), "loci": set(), "since": timezone.localdate(row.created_at),
                "litter": mouse.litter, "mouse": None if mouse.litter_id else mouse, "cage": mouse.cage})
            group["mice"].add(mouse.uid)
            group["loci"].add(str(row.locus))
            group["since"] = min(group["since"], timezone.localdate(row.created_at))
        for group_key, group in groups.items():
            due = group["since"] + timedelta(days=policy.genotype_due_days)
            who = f"litter {group['litter']}" if group["litter"] else f"mouse {group['mouse']}"
            yield TaskSpec(
                key=f"genotype:{group_key}", due_on=due, priority=P.HIGH if today > due else P.NORMAL,
                title=f"Genotype {who}: {len(group['mice'])} {'mouse' if len(group['mice']) == 1 else 'mice'} at {', '.join(sorted(group['loci']))}",
                detail=", ".join(sorted(group["mice"])), litter=group["litter"], mouse=group["mouse"],
                cage=group["cage"])


@register
class ProtocolCompliance(Rule):
    key = "protocol"

    def evaluate(self, lab, today, policy):
        for protocol in Protocol.objects.filter(lab=lab, is_active=True).annotate(used=Count("mice")):
            if protocol.expires_on:
                left = (protocol.expires_on - today).days
                if left <= policy.protocol_expiry_warning_days:
                    state = f"expires in {left} d" if left >= 0 else f"expired {-left} d ago"
                    yield TaskSpec(key=f"protocol:expiry:{protocol.pk}", due_on=protocol.expires_on,
                                   priority=P.URGENT if left < 14 else P.HIGH,
                                   title=f"Protocol {protocol} {state}")
            limit = protocol.animal_limit
            if limit and protocol.used >= policy.protocol_usage_warning_fraction * limit:
                yield TaskSpec(key=f"protocol:usage:{protocol.pk}",
                               priority=P.URGENT if protocol.used >= limit else P.HIGH,
                               title=f"Protocol {protocol}: {protocol.used} of {limit} animals used")


# ── sync ────────────────────────────────────────────────────────────────────

def run_rules(lab: Lab, today: date | None = None) -> dict[str, int]:
    """Evaluate every registered rule for one lab and sync Task rows."""
    today = today or timezone.localdate()
    policy = lab.policy
    stats = {"opened": 0, "updated": 0, "closed": 0, "failed_rules": 0}
    for rule in RULES.values():
        try:
            with transaction.atomic():
                _sync(rule, lab, today, policy, stats)
        except Exception:
            log.exception("rule %s failed for lab %s", rule.key, lab)
            stats["failed_rules"] += 1
    return stats


def _values(spec: TaskSpec) -> dict:
    return {"title": spec.title[:200], "detail": spec.detail, "due_on": spec.due_on, "priority": int(spec.priority),
            **{link: getattr(spec, link) for link in LINKS}}


def _differs(task: Task, values: dict) -> bool:
    for name, value in values.items():
        if name in LINKS:
            if getattr(task, f"{name}_id") != (value.pk if value is not None else None):
                return True
        elif getattr(task, name) != value:
            return True
    return False


def _task_key(rule: Rule, spec: TaskSpec) -> str:
    """Namespace task keys by rule so two rules (or add-ons) can never collide."""
    return spec.key if spec.key.startswith(f"{rule.key}:") else f"{rule.key}:{spec.key}"


def _sync(rule: Rule, lab: Lab, today: date, policy: ColonyPolicy, stats: dict) -> None:
    live = {_task_key(rule, spec): spec for spec in rule.evaluate(lab, today, policy)}
    snoozed = set(Task.objects.filter(lab=lab, rule=rule.key, status=Task.Status.DISMISSED,
                                      snoozed_until__gte=today).values_list("key", flat=True))
    open_tasks = {t.key: t for t in Task.objects.filter(lab=lab, rule=rule.key, status=Task.Status.OPEN)}
    for key, spec in live.items():
        if key in snoozed:
            continue
        values = _values(spec)
        task = open_tasks.get(key)
        if task is None:
            Task.objects.create(lab=lab, rule=rule.key, key=key, **values)
            stats["opened"] += 1
        elif _differs(task, values):
            for name, value in values.items():
                setattr(task, name, value)
            task.save()
            stats["updated"] += 1
    for key, task in open_tasks.items():
        if key not in live:
            task.status, task.auto_resolved, task.resolved_at = Task.Status.DONE, True, timezone.now()
            task.save(update_fields=["status", "auto_resolved", "resolved_at", "updated_at"])
            stats["closed"] += 1


# ── refresh after workflows ─────────────────────────────────────────────────

# One event per workflow that can open or clear a task. Per-pup and follow-on
# events (mouse.weaned, mouse.added, genotype.inconsistent) are left out so a
# wean re-syncs once, not once per pup. task.* events are left out so marking a
# task done doesn't immediately re-open it; the daily run does that if the
# condition still holds.
REFRESH_ON = ("cage.opened", "cage.closed", "mouse.moved", "mouse.exited", "mouse.genotyped",
              "mating.setup", "mating.ended", "litter.recorded", "litter.weaned", "litter.lost",
              "litter.paternity_confirmed")


def _refresh_after_workflow(event) -> None:
    from django.conf import settings
    if getattr(settings, "COLONY_REFRESH_TASKS_ON_EVENT", True):
        run_rules(event.lab)


def _connect_refresh() -> None:
    from .events import subscribe
    subscribe(*REFRESH_ON)(_refresh_after_workflow)


_connect_refresh()

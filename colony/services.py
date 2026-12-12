"""
Workflow layer: the only code that changes colony state.

* Each function is atomic and checks invariants before it writes.
* Each function emits domain events (colony.events.emit). Those are the audit
  trail, the per-mouse timeline, and the hook that add-ons listen to.
* API views, admin actions, importers, and add-ons call these functions instead
  of saving models directly, so the biology lives in one place.
"""

from __future__ import annotations

from datetime import date, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from colony_core import genetics
from colony_core.generations import Generation, offspring_generation
from colony_core.policy import FEMALE, MALE, breeder_problems, split_into_cages

from .events import emit
from .models import (Cage, Counter, CustomField, Genotype, Lab, Litter, Locus, Mating, MatingMember,
                     Membership, Mouse, Task)

ALIVE = Mouse.Status.ALIVE
SIRE, DAM = MatingMember.Role.SIRE, MatingMember.Role.DAM


class ColonyError(Exception):
    """A workflow would break a colony invariant. The message is written for end users."""


def _today() -> date:
    return timezone.localdate()


def _locked(obj):
    """Lock obj's row for the rest of the transaction and reload it, so checks see committed state.

    Without this, two requests holding the same stale object (a double-submitted wean, say) both
    pass the status check and both write.
    """
    type(obj).objects.select_for_update().get(pk=obj.pk)
    obj.refresh_from_db()
    return obj


# ── identifiers and custom fields ───────────────────────────────────────────

@transaction.atomic
def next_id(lab: Lab, key: str, prefix: str, width: int = 5) -> str:
    try:
        counter = Counter.objects.select_for_update().get(lab=lab, key=key)
    except Counter.DoesNotExist:
        try:  # savepoint: a concurrent first ID for this lab may create the row first
            with transaction.atomic():
                Counter.objects.create(lab=lab, key=key)
        except IntegrityError:
            pass
        counter = Counter.objects.select_for_update().get(lab=lab, key=key)
    counter.value += 1
    counter.save(update_fields=["value"])
    return f"{prefix}{counter.value:0{width}d}"


def _fresh_id(lab: Lab, key: str, prefix: str, model, field: str, width: int = 5) -> str:
    """Next unused ID in a per-lab sequence, skipping any that were entered by hand."""
    while True:
        candidate = next_id(lab, key, prefix, width)
        if not model.objects.filter(lab=lab, **{field: candidate}).exists():
            return candidate


def clean_extra(lab: Lab, target: str, extra: dict | None) -> dict:
    """Validate custom-field values against the lab's CustomField definitions."""
    definitions = {f.key: f for f in CustomField.objects.filter(lab=lab, target=target)}
    extra = dict(extra or {})
    unknown = set(extra) - set(definitions)
    if unknown:
        raise ColonyError(f"unknown custom field(s) for {target}: {', '.join(sorted(unknown))}")
    cleaned = {}
    for key, definition in definitions.items():
        value = extra.get(key)
        if value in (None, ""):
            if definition.required:
                raise ColonyError(f"custom field '{definition.label}' is required")
            continue
        try:
            if definition.type == CustomField.Type.NUMBER:
                if isinstance(value, bool):
                    raise ValueError
                value = float(value)
            elif definition.type == CustomField.Type.BOOLEAN:
                if not isinstance(value, bool):
                    raise ValueError
            elif definition.type == CustomField.Type.DATE:
                value = date.fromisoformat(str(value)).isoformat()
            elif definition.type == CustomField.Type.CHOICE:
                if value not in definition.options:
                    raise ValueError
            else:
                value = str(value)
        except (TypeError, ValueError):
            raise ColonyError(f"invalid value for '{definition.label}' ({definition.type}): {value!r}") from None
        cleaned[key] = value
    return cleaned


def log_edit(lab: Lab, actor, *, fields: list[str], mouse=None, cage=None) -> None:
    """Audit a direct field edit (notes, ear tag, corrections) made outside a workflow."""
    emit("record.edited", lab=lab, actor=actor, mouse=mouse, cage=cage, payload={"fields": fields})



def ensure_same_lab(lab: Lab, **objects) -> None:
    """Refuse references to another lab's strains, protocols, cages, or mice."""
    for name, obj in objects.items():
        if obj is not None and getattr(obj, "lab_id", lab.pk) != lab.pk:
            raise ColonyError(f"{name} {obj} belongs to another lab")


# ── cages ───────────────────────────────────────────────────────────────────

@transaction.atomic
def create_cage(lab: Lab, *, kind: str = Cage.Kind.HOLDING, barcode: str = "", rack=None, position: str = "",
                protocol=None, cost_center: str = "", opened_on: date | None = None, extra: dict | None = None,
                actor=None) -> Cage:
    ensure_same_lab(lab, protocol=protocol)
    if barcode and Cage.objects.filter(lab=lab, barcode=barcode).exists():
        raise ColonyError(f"cage {barcode} already exists")
    cage = Cage.objects.create(
        lab=lab, kind=kind, barcode=barcode or _fresh_id(lab, "cage", "C-", Cage, "barcode"),
        rack=rack, position=position, protocol=protocol, cost_center=cost_center,
        opened_on=opened_on or _today(), extra=clean_extra(lab, "cage", extra))
    emit("cage.opened", lab=lab, actor=actor, cage=cage, effective_date=cage.opened_on, payload={"kind": kind})
    return cage


def _ensure_room(cage: Cage, incoming: int) -> None:
    if cage.status != Cage.Status.ACTIVE:
        raise ColonyError(f"cage {cage} is closed")
    occupants = cage.residents().count()
    if occupants + incoming > cage.capacity():
        raise ColonyError(f"cage {cage} would hold {occupants + incoming} adults (max {cage.capacity()})")


@transaction.atomic
def close_cage(cage: Cage, *, on: date | None = None, actor=None) -> Cage:
    cage = _locked(cage)
    if cage.status == Cage.Status.CLOSED:
        raise ColonyError(f"cage {cage} is already closed")
    if cage.residents().exists():
        raise ColonyError(f"cage {cage} still holds live mice; move or exit them first")
    if cage.matings.filter(status=Mating.Status.ACTIVE).exists():
        raise ColonyError(f"cage {cage} has an active mating; end it first")
    cage.status, cage.closed_on = Cage.Status.CLOSED, on or _today()
    cage.save(update_fields=["status", "closed_on", "updated_at"])
    emit("cage.closed", lab=cage.lab, actor=actor, cage=cage, effective_date=cage.closed_on)
    return cage


# ── mice ────────────────────────────────────────────────────────────────────

@transaction.atomic
def add_mouse(lab: Lab, *, sex: str, dob: date | None = None, strain=None, generation: str = "", cage=None,
              genotypes: dict[str, str] | None = None, origin: str = Mouse.Origin.VENDOR, source: str = "",
              ear_tag: str = "", protocol=None, uid: str = "", extra: dict | None = None, actor=None) -> Mouse:
    """Register a founder: purchased, imported, or carried over from a legacy system."""
    if uid and Mouse.objects.filter(lab=lab, uid=uid).exists():
        raise ColonyError(f"mouse {uid} already exists")
    ensure_same_lab(lab, strain=strain, cage=cage, protocol=protocol)
    if cage is not None:
        _ensure_room(cage, 1)
    mouse = Mouse.objects.create(
        lab=lab, uid=uid or _fresh_id(lab, "mouse", lab.id_prefix, Mouse, "uid"), sex=sex, dob=dob,
        strain=strain, generation=generation, cage=cage, origin=origin, source=source, ear_tag=ear_tag,
        protocol=protocol, extra=clean_extra(lab, "mouse", extra))
    emit("mouse.added", lab=lab, actor=actor, mouse=mouse, cage=cage, effective_date=dob,
         payload={"origin": origin, "source": source})
    for symbol, value in (genotypes or {}).items():
        record_genotype(mouse, symbol, value, method="reported", actor=actor)
    return mouse


@transaction.atomic
def import_mouse(lab: Lab, *, uid: str, sex: str, dob: date | None = None, cage=None, sire=None, dam=None,
                 strain=None, generation: str = "", ear_tag: str = "", extra: dict | None = None, notes: str = "",
                 exit_status: str | None = None, exit_date: date | None = None, exit_reason: str = "",
                 source: dict | None = None, actor=None) -> Mouse:
    """Carry a mouse over from a legacy record, with its ID, parents, and (if it has left) its exit.

    Unlike add_mouse this keeps the legacy ID and links recorded parents. A mouse that has already
    exited skips the cage-capacity check, because historical cages held animals at different times.
    `source` (file, sheet, row) goes into the event payload so every imported record traces back.
    """
    uid = str(uid).strip()
    if not uid:
        raise ColonyError("an imported mouse needs an ID")
    if Mouse.objects.filter(lab=lab, uid=uid).exists():
        raise ColonyError(f"mouse {uid} already exists")
    if sex not in (MALE, FEMALE, Mouse.Sex.UNKNOWN):
        raise ColonyError(f"mouse {uid}: sex must be M, F, or U")
    ensure_same_lab(lab, strain=strain, cage=cage, sire=sire, dam=dam)
    if sire is not None and sire.sex != MALE:
        raise ColonyError(f"mouse {uid}: recorded father {sire} is not male")
    if dam is not None and dam.sex != FEMALE:
        raise ColonyError(f"mouse {uid}: recorded mother {dam} is not female")
    if dob is not None and dob > _today():
        raise ColonyError(f"mouse {uid}: date of birth {dob} is in the future")
    if exit_status is not None:
        if exit_status == ALIVE or exit_status not in Mouse.Status.values:
            raise ColonyError(f"mouse {uid}: invalid exit status {exit_status!r}")
        if exit_date is None:
            raise ColonyError(f"mouse {uid}: an exit needs a date")
        if dob is not None and exit_date < dob:
            raise ColonyError(f"mouse {uid}: exit date {exit_date} is before birth {dob}")
    elif cage is not None:
        _ensure_room(cage, 1)
    mouse = Mouse.objects.create(
        lab=lab, uid=uid, sex=sex, dob=dob, strain=strain, generation=generation, cage=cage, sire=sire, dam=dam,
        origin=Mouse.Origin.BRED, source="legacy import", ear_tag=ear_tag, notes=notes,
        extra=clean_extra(lab, "mouse", extra))
    emit("mouse.imported", lab=lab, actor=actor, mouse=mouse, cage=cage, effective_date=dob,
         payload={"source": source or {}, "sire": sire.uid if sire else None, "dam": dam.uid if dam else None})
    if exit_status is not None:
        mouse.status, mouse.exit_date, mouse.exit_reason = exit_status, exit_date, exit_reason
        mouse.save(update_fields=["status", "exit_date", "exit_reason", "updated_at"])
        emit("mouse.exited", lab=lab, actor=actor, mouse=mouse, cage=cage, effective_date=exit_date,
             payload={"status": exit_status, "reason": exit_reason, "imported": True})
    return mouse


@transaction.atomic
def record_wean_history(litter: Litter, *, weaned_on: date, weaned_count: int | None = None,
                        pups: list[Mouse] | None = None, actor=None) -> Litter:
    """Mark a legacy litter weaned and link the pups that already exist as records.

    wean_litter creates new pup records; an import already has them (with their own IDs),
    so this only closes the litter and attaches the pups whose dam and birth date match.
    """
    litter = _locked(litter)
    if litter.status != Litter.Status.NURSING:
        raise ColonyError(f"litter {litter} is already {litter.status}")
    if weaned_on < litter.birth_date:
        raise ColonyError(f"litter {litter}: wean date {weaned_on} is before birth {litter.birth_date}")
    if weaned_on > timezone.localdate():
        raise ColonyError(f"litter {litter}: wean date {weaned_on} is in the future")
    pups = list(pups or [])
    for pup in pups:
        if pup.lab_id != litter.lab_id or pup.dob != litter.birth_date or (
                litter.dam_id and pup.dam_id not in (None, litter.dam_id)):
            raise ColonyError(f"{pup} doesn't match litter {litter} (dam or birth date differ)")
        if pup.litter_id not in (None, litter.pk):
            raise ColonyError(f"{pup} already belongs to another litter")
    count = weaned_count if weaned_count is not None else len(pups)
    if len(pups) > count:
        raise ColonyError(f"litter {litter}: {len(pups)} pups linked but only {count} weaned")
    if count > litter.born_alive:
        raise ColonyError(f"litter {litter}: {count} weaned, but only {litter.born_alive} born alive")
    litter.status, litter.weaned_on, litter.weaned_count = Litter.Status.WEANED, weaned_on, count
    litter.save(update_fields=["status", "weaned_on", "weaned_count", "updated_at"])
    for pup in pups:
        pup.litter = litter
        pup.save(update_fields=["litter", "updated_at"])
    emit("litter.weaned", lab=litter.lab, actor=actor, litter=litter, mating=litter.mating,
         effective_date=weaned_on, payload={"count": count, "pups": [p.uid for p in pups], "imported": True})
    return litter


@transaction.atomic
def mark_genotype_pending(mouse: Mouse, locus, *, reason: str = "", actor=None) -> Genotype:
    """Record that a locus still needs a result (assay failed, re-tail requested). Never overwrites a result."""
    locus = _locus(mouse.lab, locus)
    existing = Genotype.objects.select_for_update().filter(mouse=mouse, locus=locus).first()
    if existing is not None and existing.status != Genotype.Status.PENDING:
        raise ColonyError(f"{mouse} already has a {existing.status} genotype at {locus.symbol}")
    row, _ = Genotype.objects.update_or_create(
        mouse=mouse, locus=locus, defaults={"value": "", "status": Genotype.Status.PENDING, "method": ""})
    emit("genotype.pending", lab=mouse.lab, actor=actor, mouse=mouse,
         payload={"locus": locus.symbol, "reason": reason})
    return row


@transaction.atomic
def move_mouse(mouse: Mouse, to_cage: Cage, *, on: date | None = None, actor=None) -> Mouse:
    if mouse.status != ALIVE:
        raise ColonyError(f"{mouse} is not alive")
    if to_cage.lab_id != mouse.lab_id:
        raise ColonyError("moving a mouse between labs is a transfer, not a move")
    if mouse.cage_id == to_cage.pk:
        return mouse
    _ensure_room(to_cage, 1)
    origin = mouse.cage
    mouse.cage = to_cage
    mouse.save(update_fields=["cage", "updated_at"])
    emit("mouse.moved", lab=mouse.lab, actor=actor, mouse=mouse, cage=to_cage, effective_date=on or _today(),
         payload={"from": origin.barcode if origin else None, "to": to_cage.barcode})
    return mouse


@transaction.atomic
def record_exit(mouse: Mouse, *, status: str, on: date | None = None, reason: str = "", actor=None) -> Mouse:
    """Death, euthanasia, transfer out, or missing. Mice are never deleted."""
    if status == ALIVE or status not in Mouse.Status.values:
        raise ColonyError(f"invalid exit status {status!r}")
    mouse = _locked(mouse)
    if mouse.status != ALIVE:
        raise ColonyError(f"{mouse} already exited ({mouse.status})")
    on = on or _today()
    mouse.status, mouse.exit_date, mouse.exit_reason = status, on, reason
    mouse.save(update_fields=["status", "exit_date", "exit_reason", "updated_at"])
    MatingMember.objects.filter(mouse=mouse, left_on__isnull=True).update(left_on=on)
    emit("mouse.exited", lab=mouse.lab, actor=actor, mouse=mouse, cage=mouse.cage, effective_date=on,
         payload={"status": status, "reason": reason})
    return mouse


# ── genotypes ───────────────────────────────────────────────────────────────

def _locus(lab: Lab, locus) -> Locus:
    if isinstance(locus, Locus):
        return locus
    try:
        return Locus.objects.get(lab=lab, symbol=locus)
    except Locus.DoesNotExist:
        raise ColonyError(f"unknown locus {locus!r}; define it first") from None


def _possible_parents(mouse: Mouse) -> tuple[list[Mouse], list[Mouse]]:
    """Recorded parents, or every breeder in the litter's mating when one isn't resolved (trios)."""
    sires = [mouse.sire] if mouse.sire_id else []
    dams = [mouse.dam] if mouse.dam_id else []
    if mouse.litter_id:
        mating = mouse.litter.mating
        sires = sires or ([mouse.litter.sire] if mouse.litter.sire_id else mating.breeders(SIRE))
        dams = dams or mating.breeders(DAM)
    return sires, dams


def parentage_verdict(mouse: Mouse, locus: Locus, genotype: str) -> bool | None:
    """True/False/None as in genetics.check_parentage, over every candidate parent pair."""
    sires, dams = _possible_parents(mouse)

    def typed(parent):
        if parent is None:
            return None
        row = parent.genotypes.filter(locus=locus).exclude(status=Genotype.Status.PENDING).first()
        return row.value if row else None

    core = locus.as_core()
    verdicts = [genetics.check_parentage(core, genotype, mouse.sex, typed(s), typed(d))
                for s in (sires or [None]) for d in (dams or [None])]
    if any(v is True for v in verdicts):
        return True
    return False if any(v is False for v in verdicts) else None


@transaction.atomic
def record_genotype(mouse: Mouse, locus, value: str, *, method: str = "PCR", sample_id: str = "",
                    assayed_on: date | None = None, actor=None) -> Genotype:
    locus = _locus(mouse.lab, locus)
    try:
        alleles = genetics.parse(value, locus.as_core(), mouse.sex)
    except genetics.GenotypeError as exc:
        raise ColonyError(str(exc)) from None
    vocabulary = set(locus.alleles.values_list("symbol", flat=True)) | {genetics.Y, genetics.UNKNOWN}
    undefined = sorted(set(alleles) - vocabulary)
    if undefined:
        raise ColonyError(f"{locus.symbol}: allele(s) {', '.join(undefined)} are not defined for this locus")
    canonical = genetics.fmt(alleles)
    before = Genotype.objects.select_for_update().filter(mouse=mouse, locus=locus).first()
    previous = {"value": before.value, "status": before.status} if before else None
    row, _ = Genotype.objects.update_or_create(
        mouse=mouse, locus=locus,
        defaults={"value": canonical, "status": Genotype.Status.CONFIRMED, "method": method,
                  "sample_id": sample_id, "assayed_on": assayed_on or _today()})
    emit("mouse.genotyped", lab=mouse.lab, actor=actor, mouse=mouse,
         payload={"locus": locus.symbol, "genotype": canonical, "method": method, "sample_id": sample_id,
                  "previous": previous})
    if parentage_verdict(mouse, locus, canonical) is False:
        if mouse.litter_id and mouse.litter.paternity_uncertain:
            hint = ("Its litter was born too soon after pairing, so the likeliest cause is a different father "
                    "(the dam was pregnant on arrival); otherwise check for a swapped sample or tag.")
        else:
            hint = "Check for a swapped sample or tag, a wrong parent, or an assay problem."
        emit("genotype.inconsistent", lab=mouse.lab, actor=actor, mouse=mouse, payload={
            "locus": locus.symbol, "genotype": canonical,
            "message": f"{mouse} typed {canonical} at {locus.symbol}, which its recorded parents cannot produce. "
                       + hint})
    return row


def _cross_loci(mating: Mating, parents: list[Mouse]) -> list[Locus]:
    """The target line's loci plus every locus a parent has a genotype row for."""
    loci = {locus.pk: locus for locus in mating.strain_produced.loci.all()} if mating.strain_produced else {}
    for parent in parents:
        for row in parent.genotypes.select_related("locus"):
            loci.setdefault(row.locus_id, row.locus)
    return sorted(loci.values(), key=lambda locus: locus.symbol)


def _cross_genotypes(mouse: Mouse, loci: list[Locus]) -> dict[str, str]:
    """Resolved genotypes, plus wild type at loci an inbred background stock cannot carry."""
    known = mouse.genotype_map()
    if not (mouse.strain and mouse.strain.is_inbred):
        return known
    carried = set(mouse.strain.loci.values_list("pk", flat=True))
    for locus in loci:
        if locus.symbol in known or locus.pk in carried:
            continue
        wt = locus.alleles.filter(is_wild_type=True).values_list("symbol", flat=True).first()
        if wt is None:
            continue
        inheritance = locus.inheritance
        if inheritance == Locus.Inheritance.MITOCHONDRIAL or (
                inheritance == Locus.Inheritance.Y_LINKED and mouse.sex == MALE):
            known[locus.symbol] = wt
        elif inheritance == Locus.Inheritance.Y_LINKED:
            known[locus.symbol] = genetics.ABSENT
        elif inheritance == Locus.Inheritance.X_LINKED and mouse.sex == MALE:
            known[locus.symbol] = f"{wt}/Y"
        else:
            known[locus.symbol] = f"{wt}/{wt}"
    return known


def predict_offspring(mating: Mating, dam: Mouse | None = None,
                      sire: Mouse | None = None) -> tuple[genetics.CrossResult | None, list[str]]:
    """Expected offspring of a sire (given, in the cage now, or the only one) and a dam; (result or None, notes)."""
    sires = [sire] if sire is not None else (mating.current(SIRE) or mating.breeders(SIRE))
    dams = [dam] if dam is not None else mating.breeders(DAM)
    if len(sires) != 1 or not dams:
        return None, ["prediction needs exactly one sire and at least one dam"]
    loci = _cross_loci(mating, [sires[0], *dams])
    dam_maps = [_cross_genotypes(d, loci) for d in dams]
    if any(m != dam_maps[0] for m in dam_maps[1:]):
        return None, ["the dams differ in genotype; record which dam delivered to predict this litter"]
    try:
        result = genetics.cross([locus.as_core() for locus in loci], _cross_genotypes(sires[0], loci), dam_maps[0])
    except genetics.GenotypeError as exc:
        return None, [str(exc)]
    return result, list(result.warnings)


# ── breeding ────────────────────────────────────────────────────────────────

def _default_line(sire: Mouse | None, dams: list[Mouse]):
    """Pups belong to the engineered parent's line, not to the inbred partner's."""
    parents = [m for m in [sire, *dams] if m is not None]
    for mouse in parents:
        if mouse.strain and not mouse.strain.is_inbred:
            return mouse.strain
    return parents[0].strain if parents else None


@transaction.atomic
def setup_mating(lab: Lab, *, sire: Mouse | None, dams: list[Mouse], cage: Cage | None = None,
                 setup_date: date | None = None, kind: str | None = None, strain_produced=None,
                 purpose: str = "", protocol=None, actor=None) -> Mating:
    """A breeding cage: one or more dams, and a sire now or later (males are often rotated between cages)."""
    setup_date = setup_date or _today()
    dams = list(dams)
    if not dams:
        raise ColonyError("a mating needs at least one dam")
    if len({d.pk for d in dams}) != len(dams) or (sire is not None and sire.pk in {d.pk for d in dams}):
        raise ColonyError("each breeder can appear only once in a mating")
    ensure_same_lab(lab, cage=cage, strain_produced=strain_produced, protocol=protocol)
    policy = lab.policy
    problems = []
    for mouse, required in ([(sire, MALE)] if sire is not None else []) + [(d, FEMALE) for d in dams]:
        if mouse.lab_id != lab.pk:
            problems.append(f"{mouse}: belongs to another lab")
            continue
        issues = breeder_problems(
            sex=mouse.sex, required_sex=required, alive=mouse.status == ALIVE, dob=mouse.dob, on=setup_date,
            in_active_mating=mouse.mating_memberships.filter(left_on__isnull=True).exists(), policy=policy)
        problems += [f"{mouse}: {issue}" for issue in issues]
    if problems:
        raise ColonyError("; ".join(problems))
    first = sire or dams[0]
    protocol = protocol or (cage.protocol if cage else None) or first.protocol
    if protocol is not None and protocol.is_expired(setup_date):
        raise ColonyError(f"protocol {protocol} has expired; renew it before setting up breeding")
    if cage is None:
        cage = create_cage(lab, kind=Cage.Kind.BREEDING, opened_on=setup_date, protocol=protocol,
                           cost_center=first.cage.cost_center if first.cage else "", actor=actor)
    mating = Mating.objects.create(
        lab=lab, code=_fresh_id(lab, "mating", "MT-", Mating, "code", width=4), cage=cage,
        kind=kind or {1: Mating.Kind.PAIR, 2: Mating.Kind.TRIO}.get(len(dams), Mating.Kind.HAREM),
        setup_date=setup_date, strain_produced=strain_produced or _default_line(sire, dams), purpose=purpose)
    for mouse, role in ([(sire, SIRE)] if sire is not None else []) + [(d, DAM) for d in dams]:
        MatingMember.objects.create(mating=mating, mouse=mouse, role=role, joined_on=setup_date)
        move_mouse(mouse, cage, on=setup_date, actor=actor)
    prediction, notes = predict_offspring(mating) if sire is not None else (None, ["no male in the cage yet"])
    emit("mating.setup", lab=lab, actor=actor, mating=mating, cage=cage, effective_date=setup_date, payload={
        "sire": sire.uid if sire else None, "dams": [d.uid for d in dams],
        "expected": prediction.table() if prediction else None, "notes": notes})
    return mating


@transaction.atomic
def remove_sire(mating: Mating, *, on: date | None = None, to_cage: Cage | None = None, actor=None) -> Mouse:
    """Take the male out of a breeding cage; the dams stay and the mating continues.

    He goes to `to_cage`, or to a new holding cage when none is given.
    """
    mating = _locked(mating)
    if mating.status != Mating.Status.ACTIVE:
        raise ColonyError(f"mating {mating} has ended")
    member = mating.members.select_for_update().filter(role=SIRE, left_on__isnull=True).first()
    if member is None:
        raise ColonyError(f"mating {mating} has no male in the cage")
    on = on or _today()
    if on < member.joined_on:
        raise ColonyError(f"{member.mouse} joined {mating} on {member.joined_on}; he can't leave before that")
    if on > _today():
        raise ColonyError(f"{on} is in the future")
    sire = member.mouse
    member.left_on = on
    member.save(update_fields=["left_on"])
    if to_cage is None:
        to_cage = create_cage(lab=mating.lab, kind=Cage.Kind.HOLDING, opened_on=on, rack=mating.cage.rack,
                              protocol=mating.cage.protocol, cost_center=mating.cage.cost_center, actor=actor)
    move_mouse(sire, to_cage, on=on, actor=actor)
    emit("mating.sire_removed", lab=mating.lab, actor=actor, mating=mating, mouse=sire, cage=mating.cage,
         effective_date=on, payload={"sire": sire.uid, "to": to_cage.barcode})
    return sire


@transaction.atomic
def add_sire(mating: Mating, sire: Mouse, *, on: date | None = None, actor=None) -> Mating:
    """Put a male into a breeding cage. If he's in another breeding cage, he leaves it the same day."""
    mating = _locked(mating)
    sire = _locked(sire)
    if mating.status != Mating.Status.ACTIVE:
        raise ColonyError(f"mating {mating} has ended")
    ensure_same_lab(mating.lab, mouse=sire)
    on = on or _today()
    if on < mating.setup_date or on > _today():
        raise ColonyError(f"{on} must be between the mating's setup ({mating.setup_date}) and today")
    if mating.members.filter(role=SIRE, left_on__isnull=True).exists():
        raise ColonyError(f"mating {mating} already has a male in the cage; take him out first")
    current = MatingMember.objects.select_for_update().filter(mouse=sire, left_on__isnull=True).first()
    if current is not None:
        if current.role != SIRE:
            raise ColonyError(f"{sire} is a dam in mating {current.mating}")
        if on < current.joined_on:
            raise ColonyError(f"{sire} joined {current.mating} on {current.joined_on}; move him after that")
        current.left_on = on
        current.save(update_fields=["left_on"])
        emit("mating.sire_removed", lab=mating.lab, actor=actor, mating=current.mating, mouse=sire,
             cage=current.mating.cage, effective_date=on, payload={"sire": sire.uid, "to": mating.cage.barcode})
    problems = breeder_problems(sex=sire.sex, required_sex=MALE, alive=sire.status == ALIVE, dob=sire.dob, on=on,
                                in_active_mating=False, policy=mating.lab.policy)
    if problems:
        raise ColonyError(f"{sire}: " + "; ".join(problems))
    MatingMember.objects.create(mating=mating, mouse=sire, role=SIRE, joined_on=on)
    move_mouse(sire, mating.cage, on=on, actor=actor)
    emit("mating.sire_added", lab=mating.lab, actor=actor, mating=mating, mouse=sire, cage=mating.cage,
         effective_date=on, payload={"sire": sire.uid, "from": current.mating.code if current else None})
    return mating


def sires_at_conception(mating: Mating, birth_date: date) -> list[tuple[Mouse, date]]:
    """Males in the cage at any point in the conception window: (mouse, date he joined that stay).

    Mouse gestation runs about 18.5 to 21 days, so the window is birth minus (gestation + 2)
    to birth minus (gestation - 1), with the lab's gestation from its policy.
    """
    gestation = mating.lab.policy.gestation_days
    start, end = birth_date - timedelta(days=gestation + 2), birth_date - timedelta(days=gestation - 1)
    found: dict[int, tuple[Mouse, date]] = {}
    for m in mating.members.filter(role=SIRE, joined_on__lte=end).select_related("mouse").order_by("joined_on"):
        if m.left_on is None or m.left_on >= start:
            found[m.mouse_id] = (m.mouse, m.joined_on)
    return list(found.values())


@transaction.atomic
def end_mating(mating: Mating, *, on: date | None = None, actor=None) -> Mating:
    mating = _locked(mating)
    if mating.status != Mating.Status.ACTIVE:
        raise ColonyError(f"mating {mating} has already ended")
    on = on or _today()
    if on < mating.setup_date:
        raise ColonyError(f"mating {mating} was set up on {mating.setup_date}; it can't end before that")
    mating.status, mating.end_date = Mating.Status.ENDED, on
    mating.save(update_fields=["status", "end_date", "updated_at"])
    mating.members.filter(left_on__isnull=True).update(left_on=on)
    emit("mating.ended", lab=mating.lab, actor=actor, mating=mating, cage=mating.cage, effective_date=on)
    return mating


@transaction.atomic
def record_litter(mating: Mating, *, birth_date: date, born_total: int, born_alive: int | None = None,
                  dam: Mouse | None = None, actor=None) -> Litter:
    lab = mating.lab
    born_alive = born_total if born_alive is None else born_alive
    if born_total < 0 or not 0 <= born_alive <= born_total:
        raise ColonyError("born_alive must be between 0 and born_total")
    dams = mating.breeders(DAM)
    if dam is None and len(dams) == 1:
        dam = dams[0]
    if dam is not None and dam.pk not in {d.pk for d in dams}:
        raise ColonyError(f"{dam} is not a dam in mating {mating}")
    if birth_date < mating.setup_date:
        raise ColonyError("the birth date is before the mating was set up")
    if birth_date > _today():
        raise ColonyError(f"the birth date {birth_date} is in the future")
    gestation = lab.policy.gestation_days
    if dam is not None:
        _locked(dam)  # serialize litter entry per dam so a double submit can't slip past the check below
        recent = Litter.objects.filter(dam=dam, birth_date__gt=birth_date - timedelta(days=gestation),
                                       birth_date__lt=birth_date + timedelta(days=gestation)).first()
        if recent is not None:
            raise ColonyError(f"{dam} already has litter {recent} born {recent.birth_date}, less than one "
                              f"gestation ({gestation} d) apart; check for a duplicate entry or the wrong dam")
    notes = []
    candidates = sires_at_conception(mating, birth_date)
    sire, paternity_uncertain = None, True
    if len(candidates) > 1:
        notes.append(f"{' and '.join(m.uid for m, _ in candidates)} were each in the cage around conception: "
                     "pups wean without a sire until paternity is confirmed")
    elif not candidates:
        notes.append("no male was recorded in the cage around conception: pups wean without a sire until "
                     "paternity is confirmed")
    else:
        candidate, joined = candidates[0]
        together = (birth_date - max(joined, mating.setup_date)).days
        if together < gestation:
            notes.append(f"born {together} d after {candidate.uid} joined (gestation is ~{gestation} d): the dam "
                         "may have been pregnant already; pups wean without a sire until paternity is confirmed")
        else:
            sire, paternity_uncertain = candidate, False
    litter = Litter.objects.create(
        lab=lab, code=_fresh_id(lab, "litter", "L-", Litter, "code", width=4), mating=mating, dam=dam, sire=sire,
        birth_date=birth_date, born_total=born_total, born_alive=born_alive,
        paternity_uncertain=paternity_uncertain)
    emit("litter.recorded", lab=lab, actor=actor, mating=mating, litter=litter, cage=mating.cage, mouse=dam,
         effective_date=birth_date, payload={"born_total": born_total, "born_alive": born_alive,
                                             "sire": sire.uid if sire else None,
                                             "paternity_uncertain": paternity_uncertain, "notes": notes})
    return litter


@transaction.atomic
def confirm_paternity(litter: Litter, *, sire: Mouse, actor=None) -> Litter:
    """Clear a litter's paternity flag once the mating's sire is confirmed as the father (e.g. by PCR)."""
    litter = _locked(litter)
    if litter.status != Litter.Status.NURSING:
        raise ColonyError(f"litter {litter} is already {litter.status}; confirm paternity before weaning")
    if not litter.paternity_uncertain:
        raise ColonyError(f"litter {litter} has no paternity question to confirm")
    if sire.pk not in {m.pk for m in litter.mating.breeders(SIRE)}:
        raise ColonyError(f"{sire} is not a sire in mating {litter.mating}")
    litter.paternity_uncertain, litter.sire = False, sire
    litter.save(update_fields=["paternity_uncertain", "sire", "updated_at"])
    emit("litter.paternity_confirmed", lab=litter.lab, actor=actor, litter=litter, mating=litter.mating,
         mouse=sire, payload={"sire": sire.uid})
    return litter


@transaction.atomic
def mark_litter_lost(litter: Litter, *, on: date | None = None, reason: str = "", actor=None) -> Litter:
    litter = _locked(litter)
    if litter.status != Litter.Status.NURSING:
        raise ColonyError(f"litter {litter} is already {litter.status}")
    litter.status = Litter.Status.LOST
    litter.notes = "\n".join(filter(None, [litter.notes, reason]))
    litter.save(update_fields=["status", "notes", "updated_at"])
    emit("litter.lost", lab=litter.lab, actor=actor, litter=litter, mating=litter.mating,
         effective_date=on or _today(), payload={"reason": reason})
    return litter


def _generation_of(mouse: Mouse | None) -> Generation | None:
    if mouse is None:
        return None
    if mouse.strain and mouse.strain.is_inbred and not mouse.generation:
        return Generation(inbred=mouse.strain.name)
    return Generation.parse(mouse.generation)


def _prefill_genotypes(pup: Mouse, loci: list[Locus], prediction: genetics.CrossResult | None) -> None:
    """Inferred genotypes where the cross decides them; pending rows (to genotype) elsewhere."""
    for locus in loci:
        if locus.inheritance == Locus.Inheritance.Y_LINKED and pup.sex == FEMALE:
            continue
        value = prediction.determined(locus.symbol, pup.sex) if prediction else None
        Genotype.objects.create(
            mouse=pup, locus=locus, value=value or "", method="parents" if value else "",
            status=Genotype.Status.INFERRED if value else Genotype.Status.PENDING)


@transaction.atomic
def wean_litter(litter: Litter, *, males: int, females: int, weaned_on: date | None = None, strain=None,
                protocol=None, actor=None) -> list[Mouse]:
    """Create identified pup records, split them by sex into weaning cages, pre-fill genotypes."""
    litter = _locked(litter)
    if litter.status != Litter.Status.NURSING:
        raise ColonyError(f"litter {litter} is already {litter.status}")
    if males < 0 or females < 0 or males + females == 0:
        raise ColonyError("wean at least one pup (mark the litter lost if none survived)")
    if males + females > litter.born_alive:
        raise ColonyError(f"weaning {males + females} pups, but only {litter.born_alive} were born alive")
    lab, mating = litter.lab, litter.mating
    ensure_same_lab(lab, strain=strain, protocol=protocol)
    policy = lab.policy
    weaned_on = weaned_on or _today()
    age = (weaned_on - litter.birth_date).days
    notes = []
    if age < policy.wean_age_days:
        notes.append(f"weaned at P{age}, before the policy age of P{policy.wean_age_days}")
    elif age > policy.wean_latest_age_days:
        notes.append(f"weaned at P{age}, after the P{policy.wean_latest_age_days} limit")

    sires = mating.breeders(SIRE)
    sire = litter.sire
    dam = litter.dam
    strain = strain or mating.strain_produced or (sire.strain if sire else None)
    if litter.paternity_uncertain:
        sire, generation_text, prediction = None, "", None
        notes.append("paternity unconfirmed (born too soon after pairing): pups have no sire, no generation, "
                     "and every genotype is pending")
    else:
        generation = offspring_generation(_generation_of(sire), _generation_of(dam))
        generation_text = "" if generation is None or generation.inbred else str(generation)
        prediction, prediction_notes = predict_offspring(mating, dam=dam, sire=sire)
        notes += prediction_notes
    loci = {locus.symbol: locus for locus in strain.loci.all()} if strain else {}
    if litter.paternity_uncertain:  # still queue genotyping at every locus the known parents carry
        for locus in _cross_loci(mating, [m for m in [dam, *sires] if m is not None]):
            loci.setdefault(locus.symbol, locus)
    if prediction:
        for locus in Locus.objects.filter(lab=lab, symbol__in=prediction.symbols):
            loci.setdefault(locus.symbol, locus)
    protocol = protocol or mating.cage.protocol

    pups: list[Mouse] = []
    for sex, count in ((MALE, males), (FEMALE, females)):
        for group in split_into_cages(count, policy.max_adults_per_cage):
            cage = create_cage(lab, kind=Cage.Kind.WEANING, opened_on=weaned_on, rack=mating.cage.rack,
                               protocol=protocol, cost_center=mating.cage.cost_center, actor=actor)
            for _ in range(group):
                pup = Mouse.objects.create(
                    lab=lab, uid=_fresh_id(lab, "mouse", lab.id_prefix, Mouse, "uid"), sex=sex,
                    dob=litter.birth_date, strain=strain, generation=generation_text, litter=litter,
                    sire=sire, dam=dam, cage=cage, protocol=protocol, origin=Mouse.Origin.BRED)
                _prefill_genotypes(pup, list(loci.values()), prediction)
                emit("mouse.weaned", lab=lab, actor=actor, mouse=pup, cage=cage, litter=litter,
                     effective_date=weaned_on)
                pups.append(pup)

    litter.status, litter.weaned_on, litter.weaned_count = Litter.Status.WEANED, weaned_on, len(pups)
    litter.save(update_fields=["status", "weaned_on", "weaned_count", "updated_at"])
    emit("litter.weaned", lab=lab, actor=actor, litter=litter, mating=mating, cage=mating.cage,
         effective_date=weaned_on, payload={"males": males, "females": females, "pups": [p.uid for p in pups],
                                            "generation": generation_text, "notes": notes})
    return pups


# ── pedigree ────────────────────────────────────────────────────────────────

def pedigree(mouse: Mouse, depth: int = 4) -> dict:
    """Ancestor tree as nested dicts. For very deep or wide queries use a recursive CTE."""
    def node(m: Mouse | None, level: int):
        if m is None:
            return None
        data = {"uid": m.uid, "sex": m.sex, "dob": m.dob.isoformat() if m.dob else None,
                "strain": str(m.strain) if m.strain else None, "generation": m.generation,
                "status": m.status, "genotypes": m.genotype_map(include_pending=True)}
        if level < depth:
            data["sire"], data["dam"] = node(m.sire, level + 1), node(m.dam, level + 1)
        return data
    return node(mouse, 0)


# ── tasks ───────────────────────────────────────────────────────────────────

@transaction.atomic
def complete_task(task: Task, *, actor=None) -> Task:
    task.status, task.resolved_at = Task.Status.DONE, timezone.now()
    task.save(update_fields=["status", "resolved_at", "updated_at"])
    emit("task.completed", lab=task.lab, actor=actor, payload={"key": task.key, "title": task.title})
    return task


@transaction.atomic
def assign_task(task: Task, user, *, actor=None) -> Task:
    """Put a name against a task, or take one off.

    Only someone who already has a role in the lab can be assigned. Assigning work to a person
    who cannot open the workspace produces a task nobody can see and nobody does, which looks
    exactly like a task somebody is handling.
    """
    if user is not None and not Membership.objects.filter(lab=task.lab, user=user).exists():
        raise ColonyError(f"{user.get_username()} is not a member of {task.lab.name}")
    task.assigned_to = user
    task.save(update_fields=["assigned_to", "updated_at"])
    emit("task.assigned", lab=task.lab, actor=actor,
         payload={"key": task.key, "title": task.title,
                  "to": user.get_username() if user is not None else None})
    return task


@transaction.atomic
def dismiss_task(task: Task, *, snooze_days: int = 7, actor=None) -> Task:
    task.status, task.resolved_at = Task.Status.DISMISSED, timezone.now()
    task.snoozed_until = _today() + timedelta(days=snooze_days)
    task.save(update_fields=["status", "resolved_at", "snoozed_until", "updated_at"])
    emit("task.dismissed", lab=task.lab, actor=actor,
         payload={"key": task.key, "title": task.title, "snoozed_until": task.snoozed_until.isoformat()})
    return task

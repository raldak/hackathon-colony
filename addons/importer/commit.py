"""
Write a reviewed import into the colony, all or nothing, through colony.services.

Order matters: loci and cages first, then founders, then mice parents-first (so each
genotype is checked against parents that already exist), then matings, then closing
cages that ended up empty.
"""

from __future__ import annotations

from datetime import date

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from colony import services
from colony.events import emit
from colony.models import Allele, Cage, CustomField, Lab, Locus, Mouse
from colony.rules import run_rules

from .analyze import FLOXED, PENDING, UNTYPED, Context, analyze
from .models import ImportBatch

EXIT_STATUSES = {"euthanized", "dead", "missing", "transferred"}


def context_for(lab: Lab) -> Context:
    policy = lab.policy
    loci = {}
    for locus in Locus.objects.filter(lab=lab).prefetch_related("alleles"):
        symbols = {a.symbol for a in locus.alleles.all()}
        loci[locus.symbol.lower()] = {"symbol": locus.symbol, "alleles": sorted(symbols),
                                      "inheritance": locus.inheritance,
                                      "kind": "transgene" if {"Tg", "0"} & symbols else FLOXED}
    occupants = dict(Mouse.objects.filter(lab=lab, status=Mouse.Status.ALIVE, cage__isnull=False)
                     .values_list("cage__barcode").annotate(n=Count("id")).values_list("cage__barcode", "n"))
    return Context(
        today=timezone.localdate(),
        max_adults_per_cage=policy.max_adults_per_cage,
        gestation_days=policy.gestation_days,
        min_breeding_age_days=policy.min_breeding_age_days,
        wean_age_days=policy.wean_age_days,
        existing_mice=set(Mouse.objects.filter(lab=lab).values_list("uid", flat=True)),
        existing_cages=dict(Cage.objects.filter(lab=lab).values_list("barcode", "status")),
        existing_occupants=occupants,
        existing_loci=loci,
    )


def run_analysis(batch: ImportBatch) -> dict:
    return analyze(batch.parsed, batch.settings, batch.decisions, context_for(batch.lab))


def _ensure_locus(lab: Lab, entry: dict) -> Locus:
    locus = Locus.objects.filter(lab=lab, symbol__iexact=entry["symbol"]).first()
    if locus:
        return locus
    locus = Locus.objects.create(lab=lab, symbol=entry["symbol"], label=entry["column"],
                                 inheritance=entry.get("inheritance", Locus.Inheritance.AUTOSOMAL),
                                 assay="imported from spreadsheet")
    if entry["kind"] == FLOXED:
        Allele.objects.create(locus=locus, symbol="+", is_wild_type=True, name="wild type")
        Allele.objects.create(locus=locus, symbol="fl", name="floxed")
    else:
        Allele.objects.create(locus=locus, symbol="0", is_wild_type=True, name="no transgene")
        Allele.objects.create(locus=locus, symbol="Tg", name=f"{entry['symbol']} transgene")
    return locus


def _parents_first(mice: list[dict]) -> list[dict]:
    by_uid = {m["uid"]: m for m in mice}
    ordered, seen = [], set()

    def visit(m, trail=()):
        if m["uid"] in seen:
            return
        if m["uid"] in trail:
            raise services.ColonyError(f"mouse {m['uid']} is its own ancestor in this sheet")
        for parent in (m["parents"]["mom"], m["parents"]["dad"]):
            if parent in by_uid:
                visit(by_uid[parent], trail + (m["uid"],))
        seen.add(m["uid"])
        ordered.append(m)

    for m in sorted(mice, key=lambda x: (x.get("dob") or "", x["uid"])):
        visit(m)
    return ordered


@transaction.atomic
def commit_batch(batch: ImportBatch, actor=None) -> dict:
    batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
    if batch.status != ImportBatch.Status.REVIEW:
        raise services.ColonyError(f"this import is already {batch.status}")
    analysis = run_analysis(batch)
    if analysis.get("error"):
        raise services.ColonyError(analysis["error"])
    if not analysis["summary"]["ready"]:
        raise services.ColonyError(f"{analysis['summary']['blocking']} item(s) still need a decision")
    lab = batch.lab
    source = {"file": batch.filename, "import": batch.pk}

    loci = {entry["symbol"]: _ensure_locus(lab, entry) for entry in analysis["loci"]}
    if not CustomField.objects.filter(lab=lab, target="mouse", key="project").exists():
        CustomField.objects.create(lab=lab, target="mouse", key="project", label="Project")

    mice = [m for m in analysis["mice"] if not m["skip"]]
    pairs = [p for p in analysis["pairs"] if p["level"] not in ("history", "skipped")]
    mating_cages = {p["cage"] for p in pairs}
    cages: dict[str, Cage] = {c.barcode: c for c in Cage.objects.filter(lab=lab)}
    cage_dates = analysis["plan"]["cage_dates"]

    def day(text):
        return date.fromisoformat(text) if text else None

    for barcode in analysis["plan"]["new_cages"]:
        cages[barcode] = services.create_cage(
            lab, barcode=barcode, opened_on=day(cage_dates.get(barcode, {}).get("opened_on")),
            kind=Cage.Kind.BREEDING if barcode in mating_cages else Cage.Kind.HOLDING, actor=actor)

    created: dict[str, Mouse] = {}
    founders = [f for f in analysis["founders"] if not f["skip"]]
    founder_genotypes = 0
    for f in founders:
        project = f["projects"][0] if len(f["projects"]) == 1 else ""
        what = ("Untagged wild-type breeder created by import (the spreadsheet records it as WT)."
                if f["wild_type"] else "Founder created by import: parent in the spreadsheet but not listed as a mouse.")
        mouse = services.import_mouse(
            lab, uid=f["uid"], sex=f["sex"], ear_tag="" if f["wild_type"] else f["uid"],
            extra={"project": project} if project else None,
            notes=what + (f" Sheet genotype text: {f['genotype_text']}" if f["genotype_text"] else ""),
            source={**source, "founder": True}, actor=actor)
        created[f["uid"]] = mouse
        for symbol, value in f["genotypes"].items():
            services.record_genotype(mouse, loci[symbol], value, method="imported", actor=actor)
            founder_genotypes += 1

    existing = {m.uid: m for m in Mouse.objects.filter(lab=lab)}
    genotype_count = pending_count = 0
    for m in _parents_first(mice):
        r = m["record"]
        parent = lambda uid: created.get(uid) or existing.get(uid) if uid else None  # noqa: E731
        notes = [r.get("notes", "")] + r.get("_placeholder_notes", [])
        if m["status"] == "moved":
            notes.append(f"Spreadsheet status: {m['status_raw']}")
        if "lost" in m["status_raw"].lower():
            notes.append("Ear tag reported lost: re-tag and confirm identity.")
        project = r.get("project", "")
        status = m["status"]
        mouse = services.import_mouse(
            lab, uid=m["uid"], sex=m["sex"], dob=date.fromisoformat(m["dob"]) if m["dob"] else None,
            cage=cages.get(m["cage"]) if m["cage"] else None,
            sire=parent(m["parents"]["dad"]), dam=parent(m["parents"]["mom"]), ear_tag=m["uid"],
            extra={"project": project} if project else None, notes="\n".join(n for n in notes if n),
            exit_status=status if status in EXIT_STATUSES else None,
            exit_date=date.fromisoformat(m["exit_date"]) if m["exit_date"] else None,
            exit_reason="recorded in imported spreadsheet",
            source={**source, "sheet": m["sheet"], "rows": m["rows"]}, actor=actor)
        created[m["uid"]] = mouse
        assayed = r.get("date_genotyped") or None
        for symbol, value in m["genotypes"].items():
            if value in (None, UNTYPED):
                continue
            if value == PENDING:
                services.mark_genotype_pending(mouse, loci[symbol], reason="assay failed or re-tail requested "
                                                                          "(from spreadsheet)", actor=actor)
                pending_count += 1
            else:
                services.record_genotype(mouse, loci[symbol], value, method="imported",
                                         assayed_on=date.fromisoformat(assayed) if assayed else None, actor=actor)
                genotype_count += 1

    def breeder(uid):
        return created.get(uid) or existing[uid]

    groups: dict[tuple[str, str], list[dict]] = {}
    for p in pairs:
        groups.setdefault((p["cage"], p["sire"]), []).append(p)
    cages_of_sire: dict[str, set] = {}
    for barcode, sire_uid in groups:
        cages_of_sire.setdefault(sire_uid, set()).add(barcode)
    # Set up every breeding cage in date order. A male used in several cages joins each one on its
    # pairing date (leaving the previous cage that day); the dams stay and keep breeding.
    ordered = sorted(groups.items(), key=lambda g: min(p["setup_date"] for p in g[1]))
    matings, mating_of, litters = [], {}, 0
    for (barcode, sire_uid), members in ordered:
        setup = min(date.fromisoformat(p["setup_date"]) for p in members)
        dam_uids = list(dict.fromkeys(p["dam"] for p in members))   # a pair with several litters: one dam
        rotating = len(cages_of_sire[sire_uid]) > 1
        mating = services.setup_mating(
            lab, sire=None if rotating else breeder(sire_uid), dams=[breeder(u) for u in dam_uids],
            cage=cages.get(barcode), setup_date=setup, purpose=members[0]["project"], actor=actor)
        if rotating:
            services.add_sire(mating, breeder(sire_uid), on=setup, actor=actor)
        matings.append(mating.code)
        mating_of[(barcode, sire_uid)] = mating
    # Litters last, so each one sees every male's comings and goings when it works out paternity.
    for key, members in ordered:
        for p in members:
            plan = p.get("litter_plan")
            if not plan:
                continue
            litter = services.record_litter(mating_of[key], birth_date=date.fromisoformat(plan["birth_date"]),
                                            born_total=plan["born"], dam=breeder(p["dam"]), actor=actor)
            litters += 1
            if plan["weaned_on"]:
                services.record_wean_history(
                    litter, weaned_on=date.fromisoformat(plan["weaned_on"]), weaned_count=plan["weaned"],
                    pups=[created[uid] for uid in plan["pups"] if uid in created], actor=actor)

    closed = []
    if batch.settings.get("close_empty_cages", True):
        for barcode in analysis["plan"]["cages_to_close"]:
            services.close_cage(cages[barcode], on=day(cage_dates.get(barcode, {}).get("closed_on")), actor=actor)
            closed.append(barcode)

    result = {
        "mice": len(mice), "founders": len(founders), "genotypes": genotype_count + founder_genotypes,
        "pending_genotypes": pending_count, "matings": matings, "litters": litters, "cages_created": analysis["plan"]["new_cages"],
        "cages_closed": closed, "alive": sum(1 for m in mice if m["status"] in ("alive", "moved")),
        "exited": sum(1 for m in mice if m["status"] in EXIT_STATUSES),
        "skipped": [m["uid"] for m in analysis["mice"] if m["skip"]],
        "founders_skipped": [f["uid"] for f in analysis["founders"] if f["skip"]],
    }
    batch.parsed = {}   # the uploaded rows are no longer needed once they're colony records
    batch.status, batch.result, batch.committed_at = ImportBatch.Status.COMMITTED, result, timezone.now()
    batch.save(update_fields=["status", "result", "committed_at", "parsed", "updated_at"])
    emit("import.committed", lab=lab, actor=actor, payload={**source, **{
        k: v for k, v in result.items() if k in ("mice", "founders", "genotypes", "matings")}})
    transaction.on_commit(lambda: run_rules(lab))
    return result

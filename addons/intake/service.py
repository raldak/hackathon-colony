"""Turn a reading into a proposal, and a confirmed proposal into colony records.

The rule this module exists to keep: a reader proposes, a person confirms. Everything here
produces rows marked with what matched, what did not, and why; the screen shows them and the
person decides. Applying only ever uses the values that came back from that screen, so a wrong
guess is something somebody saw and corrected rather than something the colony quietly absorbed.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime

from django.db import transaction
from django.utils import timezone

from colony import services
from colony.models import Cage, Genotype, Locus, Mouse

from . import csv_reader, vision
from .models import Reading

# What the lab's own allele list says a call means. The keys are csv_reader.CALLS meanings.
ZYGOSITY = {
    "two copies": ("{mut}/{mut}", "both copies carry the allele"),
    "one copy": ("{mut}/{wt}", "one copy carries it"),
    "no copies": ("{wt}/{wt}", "neither copy carries it"),
}


class IntakeError(Exception):
    """Something the person who uploaded the file needs to read and act on."""


# ── matching what a file says to what the colony holds ──────────────────────

def find_animal(lab, label: str) -> Mouse | None:
    """An ID in a result file names an animal by uid or by ear tag, and rarely matches case."""
    label = (label or "").strip()
    if not label:
        return None
    alive = Mouse.objects.filter(lab=lab).select_related("strain")
    for lookup in ({"uid__iexact": label}, {"ear_tag__iexact": label}):
        found = list(alive.filter(**lookup)[:2])
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            return None            # ambiguous: let the person pick rather than guess
    return None


def find_locus(lab, assay: str) -> Locus | None:
    """An assay name is the gene, the short label, or something close to either."""
    assay = (assay or "").strip()
    if not assay:
        return None
    loci = Locus.objects.filter(lab=lab).prefetch_related("alleles")
    for lookup in ({"symbol__iexact": assay}, {"label__iexact": assay},
                   {"symbol__istartswith": assay}, {"label__istartswith": assay}):
        found = list(loci.filter(**lookup)[:2])
        if len(found) == 1:
            return found[0]
    return None


def suggest_genotype(locus: Locus, meaning: str | None) -> tuple[str, str]:
    """A genotype string the person can accept or overwrite, plus why it is being suggested.

    Only offered when the locus has exactly one non-wild-type allele: with two, "HOM" does not
    say which one, and guessing would be inventing a result.
    """
    if meaning is None:
        return "", "that word is not one this reader knows, so nothing is suggested"
    if meaning == "no call":
        return "", "the assay did not give a result"
    alleles = list(locus.alleles.all())
    wild = [a.symbol for a in alleles if a.is_wild_type]
    mutant = [a.symbol for a in alleles if not a.is_wild_type]
    if len(mutant) != 1 or len(wild) != 1:
        return "", (f"{locus.symbol} has {len(mutant)} non-wild-type allele(s) on file, so a call of "
                    f"this kind does not say which one. Pick the genotype yourself.")
    if meaning == "present, zygosity not stated":
        return "", (f"the result says the allele is there but not how many copies, so it could be "
                    f"{mutant[0]}/{mutant[0]} or {mutant[0]}/{wild[0]}. Pick one.")
    template, why = ZYGOSITY[meaning]
    return template.format(mut=mutant[0], wt=wild[0]), why


# What people actually type in a loading order for a lane that holds no animal.
NEGATIVE_CONTROLS = {"water", "h2o", "ntc", "blank", "empty", "none", "negative", "neg",
                     "no template", "negative control", "neg control", "-", "wt control", "nc"}
POSITIVE_CONTROLS = {"positive", "pos", "positive control", "pos control", "+", "pc",
                     "ladder", "marker", "mw", "100 bp", "1 kb"}


def _is_control(label: str) -> str | None:
    """"water" or "+ control" names a control lane, not an animal the colony has lost."""
    cleaned = label.strip().lower().strip("+-").strip()
    if cleaned in NEGATIVE_CONTROLS or label.strip().lower() in NEGATIVE_CONTROLS:
        return "negative"
    if cleaned in POSITIVE_CONTROLS or label.strip().lower() in POSITIVE_CONTROLS:
        return "positive"
    return None


def _parse_date(text: str) -> str:
    for shape in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%d-%b-%Y", "%Y/%m/%d", "%m/%d/%y"):
        try:
            return datetime.strptime(text.strip(), shape).date().isoformat()
        except (ValueError, AttributeError):
            continue
    return ""


# ── genotyping files ────────────────────────────────────────────────────────

def read_genotype_file(lab, data: bytes, *, filename: str, source: str = "", actor=None) -> Reading:
    """Parse the file, match every row against the colony, and keep it for review."""
    try:
        parsed = csv_reader.parse(data, filename=filename)
    except csv_reader.ReadError as exc:
        raise IntakeError(str(exc)) from None

    rows = []
    for item in parsed.results:
        animal = find_animal(lab, item.animal)
        locus = find_locus(lab, item.assay)
        problems: list[str] = []
        if animal is None:
            problems.append(f"No animal in {lab.name} is called {item.animal!r}. "
                            f"Check the ID, or leave this row out.")
        elif animal.status != Mouse.Status.ALIVE:
            problems.append(f"{animal.uid} is recorded as {animal.get_status_display().lower()}. "
                            f"A result can still be recorded; check it is the right animal.")
        if locus is None:
            problems.append(f"No locus in {lab.name} matches the assay {item.assay!r}. "
                            f"Pick one, or set this locus up first.")

        value, why = suggest_genotype(locus, item.meaning) if locus else ("", "")
        existing = None
        if animal and locus:
            row = Genotype.objects.filter(mouse=animal, locus=locus).first()
            if row and row.status != Genotype.Status.PENDING:
                existing = {"value": row.value, "status": row.status}
                if value and row.value != value:
                    problems.append(f"{animal.uid} is already recorded as {row.value} at "
                                    f"{locus.symbol}. Applying this would change it.")

        rows.append({
            "row": item.row,
            "animal": item.animal,
            "assay": item.assay,
            "reported": item.reported,
            "meaning": item.meaning,
            "date": _parse_date(item.date),
            "mouse": animal.pk if animal else None,
            "mouse_uid": animal.uid if animal else None,
            "locus": locus.pk if locus else None,
            "locus_symbol": locus.symbol if locus else None,
            "alleles": [a.symbol for a in locus.alleles.all()] if locus else [],
            "value": value,
            "why": why,
            "existing": existing,
            "problems": problems,
            # A row is only pre-ticked when there is nothing to query and a value to record.
            "include": bool(animal and locus and value and not problems),
        })

    return Reading.objects.create(
        lab=lab, kind=Reading.Kind.GENOTYPE_FILE, filename=filename[:200],
        source=source[:120] or "a genotyping results file", created_by=actor,
        proposal={"shape": parsed.shape, "animal_column": parsed.animal_column,
                  "assays": parsed.assays, "problems": parsed.problems, "rows": rows})


@transaction.atomic
def apply_genotypes(reading: Reading, confirmed: list[dict], *, actor=None) -> dict:
    """Record the rows the person ticked, using the values they left on the screen.

    ``confirmed`` comes back from the review screen. Nothing from the proposal is trusted here:
    each row names a mouse, a locus and a value, and all three are checked against this lab.
    """
    if reading.status != Reading.Status.REVIEW:
        raise IntakeError(f"This reading was already {reading.get_status_display().lower()}.")

    recorded, skipped = [], []
    for item in confirmed:
        value = (item.get("value") or "").strip()
        mouse = Mouse.objects.filter(pk=item.get("mouse"), lab=reading.lab).first()
        locus = Locus.objects.filter(pk=item.get("locus"), lab=reading.lab).first()
        label = item.get("animal") or (mouse.uid if mouse else "?")
        if mouse is None or locus is None or not value:
            skipped.append({"animal": label, "why": "needs an animal, a locus and a genotype"})
            continue
        try:
            row = services.record_genotype(
                mouse, locus, value, method=item.get("method") or "reported",
                sample_id=(item.get("sample_id") or "")[:40],
                assayed_on=date.fromisoformat(item["date"]) if item.get("date") else None,
                actor=actor)
        except services.ColonyError as exc:
            skipped.append({"animal": label, "locus": locus.symbol, "why": str(exc)})
            continue
        recorded.append({"animal": mouse.uid, "locus": locus.symbol, "value": row.value})

    reading.status = Reading.Status.APPLIED
    reading.applied_at = timezone.now()
    reading.result = {"recorded": recorded, "skipped": skipped}
    reading.save(update_fields=["status", "applied_at", "result", "updated_at"])
    return reading.result


def discard(reading: Reading) -> Reading:
    if reading.status != Reading.Status.REVIEW:
        raise IntakeError(f"This reading was already {reading.get_status_display().lower()}.")
    reading.status = Reading.Status.DISCARDED
    reading.save(update_fields=["status", "updated_at"])
    return reading


# ── a photograph of a gel ───────────────────────────────────────────────────

def read_gel_photo(lab, data: bytes, *, filename: str, locus_id=None, lane_labels=None,
                   note: str = "", actor=None) -> Reading:
    """Read the bands, pair each lane with the animal the person says is in it.

    The lane labels come from the person, not the image: who loaded which well is something only
    they know. The reading supplies the bands; the call stays theirs to make.
    """
    seen = vision.read_gel(data, note=note)
    locus = Locus.objects.filter(pk=locus_id, lab=lab).prefetch_related("alleles").first()
    labels = {int(k): str(v) for k, v in (lane_labels or {}).items() if str(k).isdigit()}

    rows = []
    for lane in seen.get("lanes", []):
        number = lane.get("lane")
        label = labels.get(number) or lane.get("label") or ""
        role = lane.get("role", "unclear")
        if label and _is_control(label):
            # People write "water", "NTC" or "+ control" in the loading order. That is a lane with
            # no animal in it, not a lane whose animal could not be found.
            role = "negative_control" if _is_control(label) == "negative" else "positive_control"
            label = ""
        animal = find_animal(lab, label) if label else None
        problems = []
        if role == "sample" and not label:
            problems.append("No animal named for this lane. Say which sample it is, or leave it out.")
        elif label and animal is None and role == "sample":
            problems.append(f"No animal in {lab.name} is called {label!r}.")
        if lane.get("confidence") == "low":
            problems.append(f"This lane was hard to read: {lane.get('problem') or 'low confidence'}.")

        rows.append({
            "lane": number,
            "role": role,
            "label": label,
            "bands": lane.get("bands", []),
            "confidence": lane.get("confidence", "low"),
            "problem": lane.get("problem", ""),
            "mouse": animal.pk if animal else None,
            "mouse_uid": animal.uid if animal else None,
            "locus": locus.pk if locus else None,
            "locus_symbol": locus.symbol if locus else None,
            "alleles": [a.symbol for a in locus.alleles.all()] if locus else [],
            "value": "",            # the call is the person's; a gel reader does not make it
            "problems": problems,
            "include": False,       # so is ticking the box
        })

    return Reading.objects.create(
        lab=lab, kind=Reading.Kind.GEL_PHOTO, filename=filename[:200], source="a gel photograph",
        created_by=actor,
        proposal={"overall": seen.get("overall", ""), "ladder_lane": seen.get("ladder_lane", 0),
                  "unreadable": seen.get("unreadable", []), "note": note[:2000],
                  "locus": locus.pk if locus else None,
                  "locus_symbol": locus.symbol if locus else None, "rows": rows})


# ── a photograph of a cage card ─────────────────────────────────────────────

def read_cage_card(lab, data: bytes, *, filename: str, cage_barcode: str = "", actor=None) -> Reading:
    """Transcribe the card and line it up against the cage and animals already on file."""
    seen = vision.read_cage_card(data)
    barcode = (cage_barcode or seen.get("cage_barcode") or "").strip()
    cage = Cage.objects.filter(lab=lab, barcode__iexact=barcode).first() if barcode else None

    notes: list[str] = []
    if not barcode:
        notes.append("No cage number could be read. Type it in before this can be applied.")
    elif cage is None:
        notes.append(f"{lab.name} has no cage {barcode!r}. Applying this would open it.")

    animals = []
    for entry in seen.get("animals", []):
        label = (entry.get("id") or "").strip()
        animal = find_animal(lab, label) if label else None
        problems = []
        if not label:
            problems.append("No ID could be read for this animal.")
        elif animal is None:
            problems.append(f"No animal in {lab.name} is called {label!r}. "
                            f"It may be new, or the tag may have been misread.")
        elif animal.cage_id != (cage.pk if cage else None):
            # Worth saying even when the cage on the card is new: that is exactly the case where
            # applying moves animals out of the cages they are recorded in.
            problems.append(f"{animal.uid} is recorded in cage "
                            f"{animal.cage.barcode if animal.cage else 'none'}, not "
                            f"{barcode or 'this one'}. Applying this would move it.")
        if entry.get("confidence") == "low":
            problems.append("This line was hard to read. Check it against the card.")
        animals.append({
            "id": label, "sex": entry.get("sex", "U"),
            "date_of_birth": entry.get("date_of_birth", ""),
            "genotype": entry.get("genotype", ""), "notes": entry.get("notes", ""),
            "read_from": entry.get("read_from", ""),
            "confidence": entry.get("confidence", "low"),
            "mouse": animal.pk if animal else None,
            "mouse_uid": animal.uid if animal else None,
            "current_cage": animal.cage.barcode if animal and animal.cage else None,
            "problems": problems,
            "include": bool(animal and not problems),
        })

    return Reading.objects.create(
        lab=lab, kind=Reading.Kind.CAGE_CARD, filename=filename[:200], source="a cage card photo",
        created_by=actor,
        proposal={"cage_barcode": barcode, "cage": cage.pk if cage else None,
                  "cage_exists": cage is not None,
                  "protocol": seen.get("protocol", ""),
                  "principal_investigator": seen.get("principal_investigator", ""),
                  "line": seen.get("line", ""), "kind": seen.get("kind", ""),
                  "date_of_birth": seen.get("date_of_birth", ""),
                  "other_text": seen.get("other_text", ""),
                  "unreadable": seen.get("unreadable", []), "notes": notes,
                  "animals": animals})


@transaction.atomic
def apply_cage_card(reading: Reading, confirmed: dict, *, actor=None) -> dict:
    """Move the animals the person ticked into the cage they confirmed.

    Only two things are written: the cage is opened if it does not exist, and each ticked animal
    is moved into it. A card is a record of where animals are, so that is what it updates. Sex,
    date of birth and genotype read off a card are shown for checking and are not written: those
    come from the records that produced them, not from a photograph of a label.
    """
    if reading.status != Reading.Status.REVIEW:
        raise IntakeError(f"This reading was already {reading.get_status_display().lower()}.")
    barcode = (confirmed.get("cage_barcode") or "").strip()
    if not barcode:
        raise IntakeError("Which cage is this? Type the cage number before applying it.")

    cage = Cage.objects.filter(lab=reading.lab, barcode__iexact=barcode).first()
    opened = False
    if cage is None:
        cage = services.create_cage(reading.lab, barcode=barcode,
                                  kind=confirmed.get("kind") or Cage.Kind.HOLDING, actor=actor)
        opened = True

    moved, skipped = [], []
    for item in confirmed.get("animals", []):
        mouse = Mouse.objects.filter(pk=item.get("mouse"), lab=reading.lab).first()
        label = item.get("id") or (mouse.uid if mouse else "?")
        if mouse is None:
            skipped.append({"animal": label, "why": "no animal on file was chosen for this line"})
            continue
        if mouse.cage_id == cage.pk:
            skipped.append({"animal": mouse.uid, "why": f"already in {cage.barcode}"})
            continue
        try:
            services.move_mouse(mouse, cage, actor=actor)
        except services.ColonyError as exc:
            skipped.append({"animal": mouse.uid, "why": str(exc)})
            continue
        moved.append({"animal": mouse.uid, "to": cage.barcode})

    reading.status = Reading.Status.APPLIED
    reading.applied_at = timezone.now()
    reading.result = {"cage": cage.barcode, "opened": opened, "moved": moved, "skipped": skipped}
    reading.save(update_fields=["status", "applied_at", "result", "updated_at"])
    return reading.result

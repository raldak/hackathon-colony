"""
Workflow layer for studies: the only code that changes experiment state.

Same contract as colony.services: each function is atomic, checks its invariants before writing,
and emits an event. API views, screens, and the cohort builder call these rather than saving
models, so the study rules live in one place.

Events emitted here:
  experiment.created   experiment.started    experiment.closed
  study.assigned       study.excluded        study.completed
  dose.given           sample.collected      sample.stored     sample.used
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from colony.events import emit
from colony.models import Lab, Mouse

from . import measures
from .models import (Assignment, AssaySession, Box, DosingEvent, Experiment, Group, HistologyPrep,
                     Measurement, Sample, Timepoint)

ALIVE = Mouse.Status.ALIVE
ASSIGNED = Assignment.Status.ASSIGNED


class StudyError(Exception):
    """A workflow would break a study invariant. The message is written for end users."""


def _today():
    return timezone.localdate()


def _locked(obj):
    """Lock this row for the rest of the transaction and reload it, so checks see committed state."""
    type(obj).objects.select_for_update().get(pk=obj.pk)
    obj.refresh_from_db()
    return obj


def eligibility_problems(mouse: Mouse, experiment: Experiment, *, on=None) -> list[str]:
    """Why this animal can't go on this study, in words a person can act on. Empty means it can.

    Breeders are refused because pulling a working breeder out of a mating silently wrecks the
    colony plan; retire it from the mating first, deliberately.
    """
    on = on or experiment.starts_on or _today()
    problems = []
    if mouse.lab_id != experiment.lab_id:
        problems.append("belongs to a different lab")
    if mouse.status != ALIVE:
        problems.append(f"is not alive ({mouse.get_status_display().lower()})")
    if mouse.exit_date and mouse.exit_date <= on:
        problems.append(f"left the colony on {mouse.exit_date}")
    if mouse.mating_memberships.filter(left_on__isnull=True).exists():
        problems.append("is an active breeder; take it out of its mating first")
    clash = (Assignment.objects.filter(mouse=mouse, status=ASSIGNED)
             .exclude(experiment=experiment).select_related("experiment").first())
    if clash is not None:
        problems.append(f"is already on study {clash.experiment.code}")
    if Assignment.objects.filter(mouse=mouse, experiment=experiment, status=ASSIGNED).exists():
        problems.append(f"is already assigned to {experiment.code}")
    if experiment.protocol_id and mouse.protocol_id and mouse.protocol_id != experiment.protocol_id:
        problems.append(f"is on protocol {mouse.protocol} but the study runs under {experiment.protocol}")
    return problems


@transaction.atomic
def start_experiment(experiment: Experiment, *, on=None, actor=None) -> Experiment:
    """Move a study from draft to running. Needs groups and at least one animal."""
    experiment = _locked(experiment)
    if experiment.status != Experiment.Status.DRAFT:
        raise StudyError(f"{experiment.code} is already {experiment.get_status_display().lower()}")
    if not experiment.groups.exists():
        raise StudyError(f"{experiment.code} has no groups yet")
    if not experiment.assignments.filter(status=ASSIGNED).exists():
        raise StudyError(f"{experiment.code} has no animals assigned yet")
    on = on or experiment.starts_on or _today()
    experiment.status = Experiment.Status.RUNNING
    experiment.starts_on = experiment.starts_on or on
    experiment.save(update_fields=["status", "starts_on", "updated_at"])
    emit("experiment.started", lab=experiment.lab, actor=actor, effective_date=on,
         payload={"experiment": experiment.code,
                  "groups": experiment.groups.count(),
                  "animals": experiment.assignments.filter(status=ASSIGNED).count()})
    return experiment


@transaction.atomic
def close_experiment(experiment: Experiment, *, status=Experiment.Status.COMPLETE, on=None,
                     actor=None) -> Experiment:
    """Finish a study. Animals still on study are completed with it, so none are left dangling."""
    experiment = _locked(experiment)
    if status not in (Experiment.Status.COMPLETE, Experiment.Status.ABANDONED):
        raise StudyError("a study closes as complete or abandoned")
    if experiment.status in (Experiment.Status.COMPLETE, Experiment.Status.ABANDONED):
        raise StudyError(f"{experiment.code} is already {experiment.get_status_display().lower()}")
    on = on or _today()
    still_on = list(experiment.assignments.filter(status=ASSIGNED))
    for assignment in still_on:
        complete_assignment(assignment, on=on, actor=actor)
    experiment.status = status
    experiment.ends_on = on
    experiment.save(update_fields=["status", "ends_on", "updated_at"])
    emit("experiment.closed", lab=experiment.lab, actor=actor, effective_date=on,
         payload={"experiment": experiment.code, "status": status, "completed": len(still_on)})
    return experiment


@transaction.atomic
def assign_mouse(experiment: Experiment, group: Group, mouse: Mouse, *, on=None, actor=None,
                 animal_label: str = "", baseline_weight_g: float | None = None) -> Assignment:
    """Put one animal in one group. Refuses rather than silently double-enrolling."""
    if group.experiment_id != experiment.pk:
        raise StudyError(f"group {group.name} belongs to another study")
    if experiment.status in (Experiment.Status.COMPLETE, Experiment.Status.ABANDONED):
        raise StudyError(f"{experiment.code} is {experiment.get_status_display().lower()}")
    on = on or experiment.starts_on or _today()
    problems = eligibility_problems(mouse, experiment, on=on)
    if problems:
        raise StudyError(f"{mouse.uid} {problems[0]}")

    assignment = Assignment.objects.create(
        experiment=experiment, group=group, mouse=mouse, assigned_on=on,
        animal_label=animal_label, baseline_weight_g=baseline_weight_g)
    emit("study.assigned", lab=experiment.lab, actor=actor, effective_date=on, mouse=mouse,
         payload={"experiment": experiment.code, "group": group.name, "assignment": assignment.pk})
    return assignment


@transaction.atomic
def exclude_mouse(assignment: Assignment, reason: str, *, on=None, actor=None) -> Assignment:
    """Drop an animal from a study. The reason is required: exclusions belong in the report."""
    reason = " ".join(str(reason or "").split())
    if not reason:
        raise StudyError("say why the animal is being excluded; it has to appear in the report")
    assignment = _locked(assignment)
    if assignment.status != ASSIGNED:
        raise StudyError(f"{assignment.mouse.uid} is already {assignment.get_status_display().lower()}")
    on = on or _today()
    if on < assignment.assigned_on:
        raise StudyError("an animal can't leave a study before it joined it")
    assignment.status = Assignment.Status.EXCLUDED
    assignment.ended_on = on
    assignment.exclusion_reason = reason[:200]
    assignment.save(update_fields=["status", "ended_on", "exclusion_reason", "updated_at"])
    emit("study.excluded", lab=assignment.experiment.lab, actor=actor, effective_date=on,
         mouse=assignment.mouse,
         payload={"experiment": assignment.experiment.code, "group": assignment.group.name,
                  "reason": assignment.exclusion_reason})
    return assignment


@transaction.atomic
def complete_assignment(assignment: Assignment, *, on=None, actor=None) -> Assignment:
    """Mark an animal's part of the study finished."""
    assignment = _locked(assignment)
    if assignment.status != ASSIGNED:
        raise StudyError(f"{assignment.mouse.uid} is already {assignment.get_status_display().lower()}")
    on = on or _today()
    assignment.status = Assignment.Status.COMPLETED
    assignment.ended_on = on
    assignment.save(update_fields=["status", "ended_on", "updated_at"])
    emit("study.completed", lab=assignment.experiment.lab, actor=actor, effective_date=on,
         mouse=assignment.mouse,
         payload={"experiment": assignment.experiment.code, "group": assignment.group.name})
    return assignment


@transaction.atomic
def record_dose(assignment: Assignment, *, given_at: datetime | None = None, amount=None, units="",
                route="", volume_ml=None, body_weight_g=None, actor=None, notes="") -> DosingEvent:
    """Record a dose actually given. Timepoints for this animal count from this moment."""
    assignment = _locked(assignment)
    if assignment.status != ASSIGNED:
        raise StudyError(f"{assignment.mouse.uid} is not on study "
                         f"({assignment.get_status_display().lower()})")
    if assignment.mouse.status != ALIVE:
        raise StudyError(f"{assignment.mouse.uid} is not alive")
    given_at = given_at or timezone.now()
    if given_at > timezone.now():
        raise StudyError("a dose can't be recorded in the future")

    group = assignment.group
    sequence = assignment.doses.count() + 1
    dose = DosingEvent.objects.create(
        assignment=assignment, given_at=given_at,
        amount=group.dose if amount is None else amount,
        units=units or group.dose_units, route=route or group.route,
        volume_ml=volume_ml, body_weight_g=body_weight_g, sequence=sequence,
        given_by=actor if getattr(actor, "is_authenticated", False) else None, notes=notes)
    emit("dose.given", lab=assignment.experiment.lab, actor=actor,
         effective_date=timezone.localdate(given_at), mouse=assignment.mouse,
         payload={"experiment": assignment.experiment.code, "group": group.name,
                  "amount": dose.amount, "units": dose.units, "route": dose.route,
                  "sequence": sequence, "given_at": given_at.isoformat()})
    return dose


def collection_schedule(assignment: Assignment, *, dose: DosingEvent | None = None) -> list[dict]:
    """When each planned timepoint falls for this animal, from the dose it was actually given.

    Returns [] with no dose: nothing to count from, and guessing a clock time would be worse than
    showing nothing.
    """
    dose = dose or assignment.doses.order_by("given_at").first()
    if dose is None:
        return []
    taken = {s.timepoint_id for s in assignment.samples.all() if s.timepoint_id}
    schedule = []
    for timepoint in assignment.experiment.timepoints.all():
        schedule.append({
            "timepoint": timepoint.pk,
            "label": timepoint.label,
            "due_at": dose.given_at + timedelta(minutes=timepoint.minutes_after_dose),
            "terminal": timepoint.terminal,
            "collected": timepoint.pk in taken,
        })
    return schedule


@transaction.atomic
def collect_sample(mouse: Mouse, tissue: str, *, uid: str, collected_at: datetime | None = None,
                   assignment: Assignment | None = None, timepoint: Timepoint | None = None,
                   preservation=Sample.Preservation.SNAP_FROZEN, amount=None, amount_units="",
                   barcode="", actor=None, notes="") -> Sample:
    """Record something taken from an animal, tied to the dose its timepoint counts from."""
    tissue = " ".join(str(tissue or "").split())
    if not tissue:
        raise StudyError("say which tissue was collected")
    uid = str(uid or "").strip()
    if not uid:
        raise StudyError("every sample needs an ID")
    collected_at = collected_at or timezone.now()
    if collected_at > timezone.now():
        raise StudyError("a sample can't be collected in the future")

    dose = None
    if assignment is not None:
        if assignment.mouse_id != mouse.pk:
            raise StudyError(f"{uid}: that assignment belongs to another animal")
        if timepoint is not None and timepoint.experiment_id != assignment.experiment_id:
            raise StudyError(f"{uid}: that timepoint belongs to another study")
        # The dose the timepoint counts from: the last one given before collection.
        dose = assignment.doses.filter(given_at__lte=collected_at).order_by("-given_at").first()
    elif timepoint is not None:
        raise StudyError(f"{uid}: a timepoint only means something with a study assignment")

    if Sample.objects.filter(lab=mouse.lab, uid=uid).exists():
        raise StudyError(f"sample ID {uid} is already used in this lab")

    sample = Sample.objects.create(
        lab=mouse.lab, uid=uid, barcode=barcode, mouse=mouse, assignment=assignment,
        timepoint=timepoint, dose=dose, tissue=tissue, collected_at=collected_at,
        preservation=preservation, amount=amount, amount_units=amount_units,
        collected_by=actor if getattr(actor, "is_authenticated", False) else None, notes=notes)
    emit("sample.collected", lab=mouse.lab, actor=actor,
         effective_date=timezone.localdate(collected_at), mouse=mouse,
         payload={"sample": uid, "tissue": tissue,
                  "experiment": assignment.experiment.code if assignment else None,
                  "timepoint": timepoint.label if timepoint else None,
                  "minutes_after_dose": sample.minutes_after_dose()})
    return sample


@transaction.atomic
def store_sample(sample: Sample, box: Box, position: str, *, actor=None) -> Sample:
    """Put a sample in one square of a box. The square has to exist and has to be free."""
    sample = _locked(sample)
    position = (position or "").strip().upper()
    if sample.status != Sample.Status.STORED:
        raise StudyError(f"{sample.uid} is {sample.get_status_display().lower()} and can't be stored")
    if sample.lab_id not in box.rack.freezer.labs_allowed():
        raise StudyError(f"{box} is in a freezer that {sample.lab.name} does not share. "
                         f"Share the freezer with that workspace first, or pick another box.")
    if not box.position_exists(position):
        raise StudyError(f"{position or 'that position'} is not a square in {box} "
                         f"({box.rows} x {box.columns})")
    taken = Sample.objects.filter(box=box, position=position).exclude(pk=sample.pk).first()
    if taken is not None:
        raise StudyError(f"{box} {position} already holds {taken.uid}")

    previous = sample.location
    sample.box, sample.position = box, position
    sample.save(update_fields=["box", "position", "updated_at"])
    emit("sample.stored", lab=sample.lab, actor=actor, mouse=sample.mouse,
         payload={"sample": sample.uid, "from": previous, "to": sample.location})
    return sample


@transaction.atomic
def use_sample(sample: Sample, *, status=Sample.Status.USED_UP, reason="", actor=None) -> Sample:
    """Mark a sample used up, discarded or shipped, and free its square."""
    sample = _locked(sample)
    if status == Sample.Status.STORED:
        raise StudyError("use store_sample to put a sample back into a box")
    if sample.status != Sample.Status.STORED:
        raise StudyError(f"{sample.uid} is already {sample.get_status_display().lower()}")
    previous = sample.location
    sample.status = status
    sample.box, sample.position = None, ""          # frees the square for the next sample
    if reason:
        sample.notes = f"{sample.notes}\n{reason}".strip()
    sample.save(update_fields=["status", "box", "position", "notes", "updated_at"])
    emit("sample.used", lab=sample.lab, actor=actor, mouse=sample.mouse,
         payload={"sample": sample.uid, "status": status, "freed": previous, "reason": reason})
    return sample


@transaction.atomic
def prep_for_histology(sample: Sample, *, fixative=HistologyPrep.Fixative.NBF, fixative_other="",
                       into_fixative_at: datetime | None = None, cassette="", orientation="",
                       stains="", medium=HistologyPrep.Medium.NONE, actor=None,
                       notes="") -> HistologyPrep:
    """Start a sample down the histology route.

    A sample can be prepped once. Trying twice is almost always a second tube that wanted its own
    sample record, so we say that rather than quietly overwriting the first prep's clock.
    """
    sample = _locked(sample)
    if sample.status != Sample.Status.STORED:
        raise StudyError(f"{sample.uid} is {sample.get_status_display().lower()} "
                         f"and can't go to histology")
    if HistologyPrep.objects.filter(sample=sample).exists():
        raise StudyError(f"{sample.uid} is already in histology. If this is a second cassette, "
                         f"collect it as its own sample so each block has its own record.")
    into_fixative_at = into_fixative_at or timezone.now()
    if into_fixative_at < sample.collected_at:
        raise StudyError(f"{sample.uid} can't go into fixative before it was collected")
    if into_fixative_at > timezone.now():
        raise StudyError("a sample can't go into fixative in the future")
    if fixative == HistologyPrep.Fixative.OTHER and not fixative_other.strip():
        raise StudyError("name the fixative")

    prep = HistologyPrep.objects.create(
        sample=sample, fixative=fixative, fixative_other=fixative_other.strip(),
        into_fixative_at=into_fixative_at, medium=medium, cassette=cassette.strip(),
        orientation=orientation.strip(), stains=stains.strip(), notes=notes,
        requested_by=actor if getattr(actor, "is_authenticated", False) else None)
    # The tube is fixed, not frozen; say so on the sample too, so the freezer list doesn't imply
    # there is something in a box waiting.
    Sample.objects.filter(pk=sample.pk).update(preservation=Sample.Preservation.FIXED)
    emit("histology.started", lab=sample.lab, actor=actor, mouse=sample.mouse,
         effective_date=timezone.localdate(into_fixative_at),
         payload={"sample": sample.uid, "tissue": sample.tissue,
                  "fixative": prep.fixative_label, "cassette": prep.cassette,
                  "stains": prep.stain_list()})
    return prep


@transaction.atomic
def advance_histology(prep: HistologyPrep, *, stage: str, out_of_fixative_at: datetime | None = None,
                      medium: str | None = None, block="", sections_cut=None,
                      section_microns=None, stains: str | None = None, actor=None,
                      notes="") -> HistologyPrep:
    """Move a prep to its next stage and record what that step produced.

    Stages only go forwards. Going back would mean the block was cut again, which is a new prep,
    and silently rewinding one would lose the first run's section count.
    """
    prep = HistologyPrep.objects.select_for_update().get(pk=prep.pk)
    order = [s for s, _ in HistologyPrep.Stage.choices]
    if stage not in order:
        raise StudyError(f"{stage} is not a histology stage")
    if order.index(stage) <= order.index(prep.stage):
        raise StudyError(f"{prep.sample.uid} is already {prep.get_stage_display().lower()}; "
                         f"stages only move forwards")

    fields = ["stage"]
    prep.stage = stage
    if out_of_fixative_at is not None:
        if out_of_fixative_at < prep.into_fixative_at:
            raise StudyError("it can't come out of fixative before it went in")
        prep.out_of_fixative_at = out_of_fixative_at
        fields.append("out_of_fixative_at")
    elif stage != HistologyPrep.Stage.IN_FIXATIVE and prep.out_of_fixative_at is None:
        prep.out_of_fixative_at = timezone.now()
        fields.append("out_of_fixative_at")
    if medium:
        prep.medium = medium
        fields.append("medium")
    if block:
        prep.block = block.strip()
        fields.append("block")
    if sections_cut is not None:
        prep.sections_cut = sections_cut
        fields.append("sections_cut")
    if section_microns is not None:
        prep.section_microns = section_microns
        fields.append("section_microns")
    if stains is not None:
        prep.stains = stains.strip()
        fields.append("stains")
    if notes:
        prep.notes = f"{prep.notes}\n{notes}".strip()
        fields.append("notes")
    prep.save(update_fields=[*dict.fromkeys(fields), "updated_at"])

    if prep.medium == HistologyPrep.Medium.PARAFFIN and stage in (
            HistologyPrep.Stage.EMBEDDED, HistologyPrep.Stage.SECTIONED,
            HistologyPrep.Stage.STAINED):
        Sample.objects.filter(pk=prep.sample_id).update(
            preservation=Sample.Preservation.EMBEDDED)
    emit("histology.advanced", lab=prep.sample.lab, actor=actor, mouse=prep.sample.mouse,
         payload={"sample": prep.sample.uid, "stage": prep.get_stage_display(),
                  "hours_in_fixative": prep.hours_in_fixative(), "block": prep.block})
    return prep


# ---------------------------------------------------------------------------
# Measurements: the numbers a study collects while it runs.
# ---------------------------------------------------------------------------

@transaction.atomic
def record_measurement(assignment: Assignment, measure: str, value: float, *,
                       recorded_on=None, units="", session: AssaySession | None = None,
                       minutes: int | None = None, actor=None, notes="") -> Measurement:
    """Record one reading, or correct the one already in that slot.

    Re-recording the same animal, measure and day is a correction rather than a second data point,
    so it overwrites. Someone who weighs an animal, misreads the scale and weighs again wants one
    weight for that day; two would put two dots on one x and quietly change the group mean.

    The old value is not thrown away silently: the correction is an event, with what it replaced.
    """
    measure = (measure or "").strip().lower().replace(" ", "_")
    if not measure:
        raise StudyError("say what was measured")
    if value is None:
        raise StudyError(f"{measure} needs a value")
    value = float(value)
    recorded_on = recorded_on or timezone.localdate()
    units = units or measures.units_of(measure)

    if session is not None:
        if session.experiment_id != assignment.experiment_id:
            raise StudyError("that session belongs to another study")
        if minutes is None:
            raise StudyError("a reading inside a session needs its timepoint in minutes")
        recorded_on = session.performed_on
        lookup = dict(assignment=assignment, session=session, measure=measure, minutes=minutes)
    else:
        if minutes is not None:
            raise StudyError("minutes only mean something inside a challenge session")
        lookup = dict(assignment=assignment, session=None, measure=measure,
                      recorded_on=recorded_on)

    existing = Measurement.objects.filter(**lookup).first()
    if existing is not None:
        was = existing.value
        if was == value and existing.units == units:
            return existing
        existing.value = value
        existing.units = units
        if notes:
            existing.notes = notes
        existing.save(update_fields=["value", "units", "notes", "updated_at"])
        emit("measurement.corrected", lab=assignment.experiment.lab, actor=actor,
             mouse=assignment.mouse, effective_date=recorded_on,
             payload={"experiment": assignment.experiment.code, "measure": measure,
                      "was": was, "now": value, "units": units})
        return existing

    reading = Measurement.objects.create(
        assignment=assignment, measure=measure, value=value, units=units,
        recorded_on=recorded_on, session=session, minutes=minutes, notes=notes,
        recorded_by=actor if getattr(actor, "is_authenticated", False) else None)
    emit("measurement.recorded", lab=assignment.experiment.lab, actor=actor,
         mouse=assignment.mouse, effective_date=recorded_on,
         payload={"experiment": assignment.experiment.code, "measure": measure,
                  "value": value, "units": units,
                  "session": str(session) if session else None, "minutes": minutes})
    return reading


@transaction.atomic
def record_many(experiment: Experiment, rows: list[dict], *, session: AssaySession | None = None,
                actor=None) -> list[Measurement]:
    """A whole screen's worth of readings in one transaction.

    All or nothing on purpose. Half a weighing round written and half refused leaves a chart that
    looks complete and is not, which is worse than an error message.
    """
    written = []
    for row in rows:
        assignment = Assignment.objects.filter(pk=row.get("assignment"),
                                               experiment=experiment).first()
        if assignment is None:
            raise StudyError(f"animal {row.get('assignment')} is not on this study")
        written.append(record_measurement(
            assignment, row["measure"], row["value"], units=row.get("units", ""),
            recorded_on=row.get("recorded_on"), session=session, minutes=row.get("minutes"),
            notes=row.get("notes", ""), actor=actor))
    return written


def _summarize(values: list[float]) -> dict:
    """Mean, SD, SEM and n for one group at one x.

    SEM rather than SD on the chart, because the question a group curve answers is "do these
    groups differ", and that is a question about the means. Both are returned: the table view
    shows SD, and somebody checking the figure should not have to recompute it.
    """
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "sem": None}
    mean = sum(values) / n
    if n == 1:
        return {"n": 1, "mean": mean, "sd": None, "sem": None}
    variance = sum((v - mean) ** 2 for v in values) / (n - 1)
    sd = variance ** 0.5
    return {"n": n, "mean": mean, "sd": sd, "sem": sd / (n ** 0.5)}


def area_under_curve(points: list[tuple[float, float]]) -> float | None:
    """Trapezoidal AUC over (minutes, value) pairs.

    The number people actually report from a tolerance test. Computed from the raw baseline, not
    the incremental one: both are used in the literature, they differ, and quietly picking one
    would make this figure disagree with the paper it ends up in. The app says which it used.
    """
    points = sorted((x, y) for x, y in points if x is not None and y is not None)
    if len(points) < 2:
        return None
    total = 0.0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        total += (x1 - x0) * (y0 + y1) / 2
    return total


def series(experiment: Experiment, measure: str, *, session: AssaySession | None = None) -> dict:
    """Everything a chart needs for one measure, already grouped.

    Summarizing on the server rather than in the browser is deliberate: the group means in the
    figure and the group means in an export then come from one piece of code, so a paper and a
    screen cannot disagree about what the mean was.
    """
    measure = (measure or "").strip().lower().replace(" ", "_")
    shape = "curve" if session is not None else measures.shape_of(measure)
    readings = (Measurement.objects
                .filter(assignment__experiment=experiment, measure=measure,
                        session=session, assignment__status=Assignment.Status.ASSIGNED)
                .select_related("assignment", "assignment__group", "assignment__mouse"))

    units = next((r.units for r in readings if r.units), measures.units_of(measure))
    # x is the day for a longitudinal measure, the minutes for a curve, and nothing for an
    # endpoint, where every animal is one dot in its group.
    buckets: dict[int, dict] = {}
    for reading in readings:
        group = reading.assignment.group
        slot = buckets.setdefault(group.pk, {
            "group": group.pk,
            "label": group.label,
            "code": group.code,
            "is_control": group.is_control,
            "points": {},
            "animals": [],
        })
        x = (reading.minutes if shape == "curve"
             else reading.recorded_on.isoformat() if shape == "longitudinal"
             else None)
        slot["points"].setdefault(x, []).append(reading.value)
        slot["animals"].append({"assignment": reading.assignment_id,
                                "uid": reading.assignment.mouse.uid,
                                "x": x, "value": reading.value})

    out = []
    for group in experiment.groups.all():
        slot = buckets.get(group.pk)
        if slot is None:
            continue
        points = [{"x": x, "values": sorted(values), **_summarize(values)}
                  for x, values in sorted(slot["points"].items(),
                                          key=lambda kv: (kv[0] is None, kv[0]))]
        entry = {k: slot[k] for k in ("group", "label", "code", "is_control")}
        entry["points"] = points
        entry["animals"] = slot["animals"]
        if shape == "curve":
            entry["auc"] = area_under_curve([(p["x"], p["mean"]) for p in points])
        out.append(entry)

    return {
        "measure": measure,
        "label": measures.label_of(measure),
        "units": units,
        "shape": shape,
        "blinded": experiment.blinded,
        "auc_basis": "raw, trapezoidal" if shape == "curve" else None,
        "groups": out,
    }


def measured_in(experiment: Experiment) -> list[dict]:
    """Which measures this study actually holds, so the UI offers only those with data."""
    rows = (Measurement.objects
            .filter(assignment__experiment=experiment)
            .values_list("measure", "session_id").distinct())
    seen: dict[str, set] = {}
    for measure, session_id in rows:
        seen.setdefault(measure, set()).add(session_id)
    return [{"measure": m, "label": measures.label_of(m), "units": measures.units_of(m),
             "shape": measures.shape_of(m), "sessions": sorted(s for s in ids if s)}
            for m, ids in sorted(seen.items())]


# ── collecting from more than one animal ────────────────────────────────────

def _tissue_slug(tissue: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", tissue.lower()).strip("-")


def suggest_uid(lab: Lab, mouse: Mouse, tissue: str, taken: set[str] | None = None) -> str:
    """A sample ID that reads as what it is: the animal, then the tissue.

    Traceability is the whole point of the ID, so the animal's own identifier leads it. If that
    exact ID is already in use — the same tissue taken twice from one animal, which happens with
    serial bleeds — a number is appended rather than the collection being refused.
    """
    base = f"{mouse.uid}-{_tissue_slug(tissue)}"
    taken = taken or set()
    if base not in taken and not Sample.objects.filter(lab=lab, uid=base).exists():
        return base
    for n in range(2, 100):
        candidate = f"{base}-{n}"
        if candidate not in taken and not Sample.objects.filter(lab=lab, uid=candidate).exists():
            return candidate
    raise StudyError(f"{base}: too many samples with that name already")


@transaction.atomic
def collect_batch(lab: Lab, mice, items, *, collected_at=None, actor=None, notes="") -> list[Sample]:
    """Take the same set of tissues from several animals in one go.

    All or nothing. A necropsy bench is the worst place to discover that eight of twelve tubes
    were recorded: either the whole round is in the database or none of it is, and the person can
    fix what was wrong and run it again without hunting for duplicates.
    """
    mice = list(mice)
    items = list(items)
    if not mice:
        raise StudyError("say which animals this was taken from")
    if not items:
        raise StudyError("say which tissues were taken")

    for mouse in mice:
        if mouse.lab_id != lab.pk:
            raise StudyError(f"{mouse.uid} is not in this workspace")

    made: list[Sample] = []
    taken: set[str] = set()
    for mouse in mice:
        for item in items:
            tissue = " ".join(str(item.get("tissue") or "").split())
            if not tissue:
                raise StudyError("every line needs a tissue")
            uid = suggest_uid(lab, mouse, tissue, taken)
            taken.add(uid)
            made.append(collect_sample(
                mouse, tissue, uid=uid, collected_at=collected_at, actor=actor, notes=notes,
                preservation=item.get("preservation") or Sample.Preservation.SNAP_FROZEN,
                amount=item.get("amount"), amount_units=item.get("amount_units", "")))
    return made

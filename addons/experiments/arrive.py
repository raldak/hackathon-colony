"""The methods section, written from the records.

ARRIVE 2.0 (Percie du Sert et al., PLoS Biology 2020) asks every animal study to report ten
essential items. Most of them are facts the app already holds — how many animals, in which groups,
allocated how, with what seed, dosed by which route, which ones left and why — and they are usually
reconstructed months later from a spreadsheet and somebody's memory. So the app writes them out.

Two rules govern everything in this module.

**No language model is involved.** Every sentence here is assembled from database rows by ordinary
Python. There is nothing for a model to embellish, and a sentence can always be traced to the
record it came from: each item carries the records it was built from.

**A fact the records do not hold is reported as a gap, never written as prose.** The app does not
know whether a power calculation was done, who was blinded, what the light cycle was, or which
statistical test the analysis will use. Those come back as a list of things to write yourself. An
export that quietly invented them would be worse than no export at all — it would read as a
complete methods section while being partly fiction.

What comes out is a draft to check and finish, not a submission.
"""

from __future__ import annotations

from datetime import date

from colony.models import Event, Mouse

from . import measures as measure_catalogue
from . import services
from .models import Assignment, AssaySession, DosingEvent, Measurement, Sample


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {many or one + 's'}"


def _join(items: list[str], separator: str = ", ") -> str:
    """A, B and C — the way a sentence reads, not the way a list prints.

    Pass a semicolon when the items themselves contain commas; otherwise the list reads as one
    long run of clauses and nobody can tell where one group ends and the next begins.
    """
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return f"{separator.join(items[:-1])} and {items[-1]}"


def _span(values: list[float], units: str, digits: int = 1) -> str:
    if not values:
        return ""
    low, high = min(values), max(values)
    if abs(high - low) < 10 ** -digits:
        return f"{low:.{digits}f} {units}"
    return f"{low:.{digits}f}–{high:.{digits}f} {units}"


def _item(number: int, title: str, sentences: list[str], sources: list[str],
          gaps: list[str]) -> dict:
    return {
        "number": number,
        "title": title,
        "text": " ".join(s for s in sentences if s),
        "sentences": [s for s in sentences if s],
        "sources": sources,
        "gaps": gaps,
    }


def report(experiment) -> dict:
    """Every ARRIVE essential item this study can answer, and every one it cannot."""
    assignments = list(Assignment.objects.filter(experiment=experiment)
                       .select_related("mouse", "mouse__strain", "group", "mouse__cage"))
    on_study = [a for a in assignments if a.status == Assignment.Status.ASSIGNED]
    groups = list(experiment.groups.all())

    items = [
        _design(experiment, groups, on_study),
        _sample_size(experiment, groups, assignments, on_study),
        _inclusion(experiment, assignments),
        _randomisation(experiment),
        _blinding(experiment, groups),
        _outcomes(experiment),
        _statistics(experiment),
        _animals(experiment, on_study),
        _procedures(experiment, assignments),
        _results(experiment),
    ]
    extra = [_ethics(experiment), _housing(experiment, on_study), _availability(experiment)]

    return {
        "study": {
            "code": experiment.code,
            "title": experiment.title,
            "aim": experiment.aim,
            "status": experiment.status,
            "starts_on": experiment.starts_on,
            "ends_on": experiment.ends_on,
            "workspace": experiment.lab.name,
        },
        "generated_on": date.today(),
        "standard": "ARRIVE 2.0 essential 10 (Percie du Sert et al., PLoS Biol 2020)",
        "written_by": "Assembled from records; no language model was involved",
        "items": items,
        "recommended": extra,
        "gaps": [gap for entry in items + extra for gap in entry["gaps"]],
    }


# ——— The essential ten ————————————————————————————————————————————————————————

def _group_phrase(group, n: int, blinded: bool) -> str:
    if blinded:
        return f"{group.code or group.name} (n={n})"
    bits = []
    if group.treatment:
        bits.append(group.treatment)
    if group.dose is not None:
        bits.append(f"{group.dose} {group.dose_units}".strip())
    if group.route and group.route != "none":
        bits.append(group.route.upper())
    if group.is_control:
        bits.append("control")
    detail = ", ".join(bits)
    return f"{group.name} ({detail}; n={n})" if detail else f"{group.name} (n={n})"


def _design(experiment, groups, on_study) -> dict:
    counted = {g.pk: sum(1 for a in on_study if a.group_id == g.pk) for g in groups}
    sentences, gaps = [], []

    if groups:
        sentences.append(
            f"Animals were allocated to {_plural(len(groups), 'group')}: "
            + _join([_group_phrase(g, counted[g.pk], experiment.blinded) for g in groups], "; ")
            + ".")
    else:
        gaps.append("No groups are defined on this study, so the design cannot be described.")

    if not any(g.is_control for g in groups) and groups:
        gaps.append("No group is marked as the control. Say which comparison the study is making.")

    sentences.append(
        "Each animal was enrolled individually and carries its own allocation, dosing and "
        "collection record, so the experimental unit recorded here is the individual animal.")
    if any(g.route == "diet" for g in groups):
        gaps.append(
            "At least one group is dosed in diet or water. Animals sharing a cage then share the "
            "treatment, so the experimental unit may be the cage rather than the animal — say "
            "which you analysed.")

    return _item(1, "Study design", sentences,
                 [f"study {experiment.code}"] + [f"group {g.name}" for g in groups], gaps)


def _sample_size(experiment, groups, assignments, on_study) -> dict:
    sentences, gaps = [], []
    excluded = [a for a in assignments if a.status != Assignment.Status.ASSIGNED]

    if on_study:
        per_group = _join([f"{g.code or g.name if experiment.blinded else g.name} "
                           f"{sum(1 for a in on_study if a.group_id == g.pk)}"
                           for g in groups], "; ")
        sentences.append(f"{_plural(len(on_study), 'animal')} were on study at the time of this "
                         f"export ({per_group}).")
    if excluded:
        sentences.append(f"A further {_plural(len(excluded), 'animal')} started the study and left "
                         f"it; see the exclusions below.")

    targets = [g.target_n for g in groups if g.target_n]
    if targets:
        sentences.append(
            "Group sizes were set before allocation: "
            f"{_join([f'{g.name} {g.target_n}' for g in groups if g.target_n])}.")

    # The app records what the group sizes were. It has no idea why, and must not imply one.
    gaps.append("No sample-size justification is recorded. State how the group size was decided — "
                "a power calculation with its effect size and power, or the practical constraint "
                "that set it.")
    return _item(2, "Sample size", sentences,
                 [f"{len(assignments)} assignment records"], gaps)


def _inclusion(experiment, assignments) -> dict:
    """The eligibility rules here are the ones the app actually enforced, not a wish list."""
    sentences = [
        "Animals were eligible for enrolment if they were alive and in this workspace, were not "
        "in an active mating, were not already on another study, and — where the study names a "
        "protocol — were on that protocol. The app refused enrolment otherwise and recorded the "
        "reason on screen."]
    gaps = []

    excluded = [a for a in assignments if a.status == Assignment.Status.EXCLUDED]
    completed = [a for a in assignments if a.status == Assignment.Status.COMPLETED]
    if excluded:
        reasons = _join([f"{a.mouse.uid} on {a.ended_on} "
                         f"({a.exclusion_reason or 'no reason recorded'})"
                         for a in excluded], "; ")
        sentences.append(f"{_plural(len(excluded), 'animal')} were excluded after enrolment: "
                         f"{reasons}.")
        sentences.append("Their readings remain in the record and are left out of the group "
                         "summaries.")
    else:
        sentences.append("No animal was excluded after enrolment.")
    if completed:
        sentences.append(f"{_plural(len(completed), 'animal')} completed the study.")

    gaps.append("No criteria for excluding data points — outliers, failed assays, samples lost in "
                "processing — are recorded. If any readings were set aside, say which and why.")
    return _item(3, "Inclusion and exclusion criteria", sentences,
                 [f"assignment {a.mouse.uid}" for a in excluded] or ["assignment records"], gaps)


def _randomisation(experiment) -> dict:
    sentences, gaps, sources = [], [], [f"study {experiment.code}"]

    if experiment.randomization_seed:
        built = (Event.objects.filter(lab=experiment.lab, kind="cohort.built",
                                      payload__experiment=experiment.code)
                 .order_by("-occurred_at").first())
        factors = list((built.payload.get("balance_by") or []) if built else [])
        sentences.append(
            "Animals were allocated by stratified randomisation: eligible animals were divided "
            + (f"by {_join(factors)} " if factors else "into strata ")
            + "and randomised within each stratum"
            + (", with weight balanced by ranking animals and dealing them out of small blocks"
               if "weight" in factors else "")
            + ".")
        sentences.append(
            f"The allocation ran from the recorded seed “{experiment.randomization_seed}”"
            + (f" on {experiment.randomized_on.date()}" if experiment.randomized_on else "")
            + ". The same animals, groups and seed reproduce the same allocation, so it can be "
              "checked.")
        if built:
            sources.append(f"event cohort.built on {built.occurred_at.date()}")
    else:
        gaps.append("No randomisation is recorded for this study: animals were assigned without "
                    "the cohort builder, or before it was used. Say how animals were allocated.")

    return _item(4, "Randomisation", sentences, sources, gaps)


def _blinding(experiment, groups) -> dict:
    sentences, gaps = [], []
    if experiment.blinded:
        coded = [g for g in groups if g.code]
        sentences.append(
            "The study is run blinded. Groups appear by code rather than by treatment throughout "
            "the app, on the animal lists and on the printed bench sheets"
            + (f" ({_join([g.code for g in coded])})" if coded else "") + ".")
        gaps.append("Who was blinded is not recorded. State which of allocation, dosing, outcome "
                    "assessment and analysis were done blind, and when the code was broken.")
    else:
        gaps.append("This study is not marked as blinded. State whether anyone was blinded at any "
                    "stage, and if nobody was, say so — ARRIVE asks either way.")
    return _item(5, "Blinding (masking)", sentences, [f"study {experiment.code}"], gaps)


def _outcomes(experiment) -> dict:
    sentences, gaps, sources = [], [], []
    held = services.measured_in(experiment)
    sessions = list(experiment.assay_sessions.all())
    timepoints = list(experiment.timepoints.all())

    if held:
        described = []
        for entry in held:
            units = f" ({entry['units']})" if entry["units"] else ""
            how = {"longitudinal": "recorded per animal per day",
                   "curve": "recorded as a time course within a challenge session",
                   "endpoint": "recorded once per animal"}[entry["shape"]]
            described.append(f"{entry['label']}{units}, {how}")
        sentences.append(f"Outcome measures recorded: {_join(described, '; ')}.")
        sources += [f"measure {entry['measure']}" for entry in held]
    for session in sessions:
        sentences.append(
            f"A {session.get_kind_display().lower()} was performed on {session.performed_on}"
            + (f" after {session.fast_hours:g} h of fasting" if session.fast_hours is not None
               else "")
            + (f", with {session.challenge_dose:g} {session.challenge_units} "
               f"{session.route or ''}".rstrip() if session.challenge_dose is not None else "")
            + ".")
        sources.append(f"assay session {session.pk}")
    if timepoints:
        sentences.append(
            "Samples were scheduled at "
            + _join([f"{t.label}" for t in timepoints])
            + ", counted from the dose each animal was actually given rather than from a clock "
              "time.")
    tissues = sorted({s.tissue for s in Sample.objects.filter(assignment__experiment=experiment)})
    if tissues:
        sentences.append(f"Tissues collected: {_join(tissues)}.")

    if not sentences:
        gaps.append("No outcome measures, sessions or samples are recorded yet, so there is "
                    "nothing to describe.")
    gaps.append("The primary outcome is not designated. Say which measure the study was designed "
                "around and which are secondary.")
    return _item(6, "Outcome measures", sentences, sources, gaps)


def _statistics(experiment) -> dict:
    """What the app computed, stated exactly — and a blunt note about what it did not."""
    held = services.measured_in(experiment)
    sentences = [
        "Group summaries are the arithmetic mean with the sample standard deviation (n−1) and the "
        "standard error of the mean, reported with the number of animals contributing to each "
        "point. A group of one animal is reported with its mean and no measure of spread.",
        "Only animals still on the study contribute to a summary; readings from excluded animals "
        "stay in the record and are left out.",
    ]
    if any(entry["shape"] == "curve" for entry in held):
        sentences.append(
            "Area under the curve was calculated by the trapezoidal rule on the raw values, "
            "without baseline correction, from the group means.")
    gaps = [
        "No statistical test was applied by the app and none is recorded. State the test, the "
        "software, what was compared with what, and — importantly — that the test was chosen "
        "before the data were seen.",
        "No correction for multiple comparisons is recorded. If several measures or timepoints "
        "are compared, say how that was handled.",
    ]
    return _item(7, "Statistical methods", sentences, ["summaries computed by the app"], gaps)


def _animals(experiment, on_study) -> dict:
    sentences, gaps = [], []
    mice = [a.mouse for a in on_study]
    if not mice:
        return _item(8, "Experimental animals", [], [],
                     ["No animals are on this study, so they cannot be described."])

    species = experiment.lab.species_info
    sexes = {"M": 0, "F": 0, "U": 0}
    for mouse in mice:
        sexes[mouse.sex] = sexes.get(mouse.sex, 0) + 1
    sex_words = _join([f"{n} {word}" for n, word in
                       ((sexes["M"], "male"), (sexes["F"], "female"),
                        (sexes["U"], "of unrecorded sex")) if n])
    sentences.append(f"{sex_words} {species.latin} were used.")

    strains = sorted({m.strain.name for m in mice if m.strain_id})
    backgrounds = sorted({m.strain.background for m in mice if m.strain_id and m.strain.background})
    if strains:
        sentences.append(f"Strain: {_join(strains)}"
                         + (f", on a {_join(backgrounds)} background" if backgrounds else "") + ".")
    else:
        gaps.append("No strain is recorded against these animals. Give the full strain name and "
                    "its background.")

    start = experiment.starts_on or date.today()
    ages = [m.age_days(start) for m in mice if m.age_days(start) is not None]
    if ages:
        sentences.append(f"Age at the start of the study: {_span([float(a) for a in ages], 'days', 0)}.")
    else:
        gaps.append("No dates of birth are recorded, so the age of these animals is unknown.")

    weights = [a.baseline_weight_g for a in on_study if a.baseline_weight_g]
    if weights:
        sentences.append(f"Weight at allocation: {_span(weights, 'g')}.")
    else:
        gaps.append("No weights were recorded at allocation.")

    origins = sorted({m.get_origin_display() for m in mice})
    vendors = sorted({m.source for m in mice if m.source})
    sentences.append(f"Origin: {_join([o.lower() for o in origins])}"
                     + (f" ({_join(vendors)})" if vendors else "") + ".")

    generations = sorted({m.generation for m in mice if m.generation})
    if generations:
        sentences.append(f"Generation: {_join(generations)}.")

    gaps.append("Health or microbiological status, and any genetic quality-control testing, are "
                "not recorded here.")
    return _item(8, "Experimental animals", sentences,
                 [f"animal {m.uid}" for m in mice], gaps)


def _procedures(experiment, assignments) -> dict:
    sentences, gaps, sources = [], [], []
    doses = list(DosingEvent.objects.filter(assignment__experiment=experiment)
                 .order_by("given_at"))

    if doses:
        routes = sorted({d.route.upper() for d in doses if d.route})
        amounts = _span([d.amount for d in doses if d.amount is not None],
                        doses[0].units or "", 2)
        volumes = [d.volume_ml for d in doses if d.volume_ml]
        sentences.append(
            f"{_plural(len(doses), 'dose')} were given"
            + (f" by {_join(routes)}" if routes else "")
            + (f", {amounts}" if amounts else "")
            + (f", in {_span(volumes, 'mL', 2)}" if volumes else "")
            + (f", on {doses[0].given_at.date()}"
               if doses[0].given_at.date() == doses[-1].given_at.date()
               else f", between {doses[0].given_at.date()} and {doses[-1].given_at.date()}")
            + ".")
        sentences.append(
            "Each dose was recorded as it was given, and every collection scheduled for that "
            "animal counts from that moment, so an animal dosed late moves its own timepoints.")
        sources.append(f"{len(doses)} dosing events")
        vehicles = sorted({g.vehicle for g in experiment.groups.all() if g.vehicle})
        if vehicles:
            sentences.append(f"Vehicle: {_join(vehicles)}.")
        else:
            gaps.append("No vehicle is recorded on the groups. Give the formulation each compound "
                        "was given in.")

    sessions = list(experiment.assay_sessions.all())
    for session in sessions:
        if session.fast_hours is not None:
            sentences.append(
                f"Before the {session.get_kind_display().lower()} on {session.performed_on}, "
                f"animals were fasted for {session.fast_hours:g} h.")

    samples = list(Sample.objects.filter(assignment__experiment=experiment)
                   .select_related("timepoint"))
    if samples:
        sentences.append(
            f"{_plural(len(samples), 'sample')} were collected and stored, each linked to the "
            "animal, the dose it followed and the timepoint it was taken at.")
        fixed = [s for s in samples if hasattr(s, "histology")]
        if fixed:
            preps = [s.histology for s in fixed]
            fixatives = _join(sorted({p.fixative_label for p in preps}))
            hours = [p.hours_in_fixative() for p in preps if p.hours_in_fixative() is not None]
            sentences.append(
                f"{_plural(len(fixed), 'sample')} went to histology, fixed in {fixatives}"
                + (f" for {_span(hours, 'h', 0)}" if hours else "") + ".")
            stains = sorted({s for p in preps for s in p.stain_list()})
            if stains:
                sentences.append(f"Stains: {_join(stains)}.")
        sources.append(f"{len(samples)} sample records")

    if not sentences:
        gaps.append("No doses, sessions or samples are recorded, so there are no procedures to "
                    "describe.")
    gaps += [
        "Anaesthesia and analgesia are not recorded: if any procedure needed them, give the agent, "
        "dose and route.",
        "The method of euthanasia and confirmation of death are not recorded.",
        "Where and when procedures were carried out, and by whom, are only partly recorded. The "
        "app knows who entered each record, which is not the same thing.",
    ]
    return _item(9, "Experimental procedures", sentences, sources, gaps)


def _results(experiment) -> dict:
    sentences, gaps, sources = [], [], []
    held = services.measured_in(experiment)
    sentences.append(
        "Results are reported as the group mean with the standard error of the mean and the "
        "number of animals behind each point. Every per-animal value is held in the record and "
        "can be exported, so any summary in this section can be recomputed from the rows it "
        "came from.")

    for entry in held:
        if entry["shape"] != "endpoint":
            continue
        series = services.series(experiment, entry["measure"])
        parts = []
        for group in series["groups"]:
            point = group["points"][0] if group["points"] else None
            if not point or point["mean"] is None:
                continue
            spread = f" ± {point['sem']:.3g}" if point["sem"] is not None else ""
            parts.append(f"{group['label']} {point['mean']:.3g}{spread} (n={point['n']})")
        if parts:
            sentences.append(f"{entry['label']} ({entry['units']}): {_join(parts)}.")
            sources.append(f"measure {entry['measure']}")

    counts = Measurement.objects.filter(assignment__experiment=experiment).count()
    if counts:
        sentences.append(f"{_plural(counts, 'reading')} are recorded on this study in total.")

    if not held:
        gaps.append("No readings are recorded, so there are no results to report.")
    return _item(10, "Results", sentences, sources, gaps)


# ——— Three of the recommended set the records can answer ——————————————————————

def _ethics(experiment) -> dict:
    sentences, gaps = [], []
    protocol = experiment.protocol
    if protocol:
        sentences.append(
            f"The work was carried out under protocol {protocol.number}"
            + (f", “{protocol.title}”" if protocol.title else "")
            + (f", approved {protocol.approved_on}" if protocol.approved_on else "")
            + (f" and valid to {protocol.expires_on}" if protocol.expires_on else "")
            + f", held by {experiment.lab.name}.")
        if protocol.expires_on and experiment.starts_on \
                and protocol.expires_on < experiment.starts_on:
            gaps.append(f"The protocol expired on {protocol.expires_on}, before this study "
                        f"started. Check which approval the work actually ran under.")
    else:
        gaps.append("No protocol is attached to this study. Give the approving body and the "
                    "protocol or licence number — ARRIVE asks for it and no journal will take the "
                    "paper without it.")
    gaps.append("Name the national or institutional guidelines the work followed.")
    return _item(0, "Ethical statement", sentences,
                 [f"protocol {protocol.number}"] if protocol else [], gaps)


def _housing(experiment, on_study) -> dict:
    sentences, gaps = [], []
    cages = {a.mouse.cage for a in on_study if a.mouse.cage_id}
    if cages:
        occupancy = [c.mice.filter(status=Mouse.Status.ALIVE).count() for c in cages]
        sentences.append(
            f"Animals were housed across {_plural(len(cages), 'cage')}, "
            f"{_span([float(o) for o in occupancy], 'animals per cage', 0)}.")
    gaps.append("Housing conditions are not recorded: give the cage type and bedding, the light "
                "cycle, temperature and humidity, the diet and water, enrichment, and whether "
                "animals were group-housed or single-housed.")
    return _item(0, "Housing and husbandry", sentences,
                 [f"cage {c.barcode}" for c in sorted(cages, key=lambda c: c.barcode)], gaps)


def _availability(experiment) -> dict:
    sentences = [
        "The per-animal values behind every figure, the allocation seed, and the dated event log "
        "for each animal are held in the study record and can be exported as CSV.",
    ]
    return _item(0, "Data availability", sentences, [f"study {experiment.code}"],
                 ["Say where the data will be deposited, and under what licence."])

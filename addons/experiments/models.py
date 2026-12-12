"""
In vivo studies: who got what, when, and where the samples went.

The spine runs one way:

    Experiment -> Group -> Assignment (one mouse) -> DosingEvent
                                     -> Sample -> a position in a box

Design decisions worth keeping:
* A mouse joins a study through an Assignment, never by a field on the mouse. A mouse can be in
  more than one study over its life, and the history has to survive the study ending.
* Nothing is deleted. A mouse that leaves a study is excluded with a date and a reason, because
  dropped animals have to appear in the final report (ARRIVE) rather than vanish from it.
* Planned timepoints are offsets ("4 h after dose"). The real clock time comes from the dose that
  was actually given, so a late dose moves its own collections and nobody recomputes by hand.
* Samples carry their own ID and live in exactly one position; a position holds one sample.
* Every change goes through addons.experiments.services and is recorded as an Event.

Species-agnostic, like the rest of the app: nothing here assumes mice.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from colony.models import Lab, Mouse, Protocol, Stamped

USER = settings.AUTH_USER_MODEL


class Experiment(Stamped):
    """One study: a question, a set of groups, and the animals assigned to them."""

    class Status(models.TextChoices):
        DRAFT = "draft"                     # being designed; groups may still change
        RUNNING = "running"                 # animals assigned, dosing under way
        COMPLETE = "complete"
        ABANDONED = "abandoned"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="experiments")
    code = models.CharField(max_length=30, help_text="Short study code, e.g. PK-2026-03")
    title = models.CharField(max_length=200)
    aim = models.TextField(blank=True, help_text="The question this study answers")
    compound = models.CharField(max_length=120, blank=True, help_text="Test article, if there is one")
    protocol = models.ForeignKey(Protocol, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="experiments")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    blinded = models.BooleanField(default=False, help_text="Hide group identity behind each group's code")
    randomization_seed = models.CharField(max_length=40, blank=True,
                                          help_text="Recorded so the assignment can be reproduced")
    randomized_on = models.DateTimeField(null=True, blank=True)
    lead = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="experiments_led")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-starts_on", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["lab", "code"], name="uniq_experiment_code"),
            models.CheckConstraint(condition=Q(ends_on__isnull=True) | Q(starts_on__isnull=True)
                                   | Q(ends_on__gte=F("starts_on")), name="experiment_ends_after_start"),
        ]
        indexes = [models.Index(fields=["lab", "status"])]

    def __str__(self):
        return f"{self.code} {self.title}"


class Group(Stamped):
    """One arm: a treatment at a dose, by a route, on a schedule.

    Dose is held per unit body weight (mg/kg) or as a flat amount, because that is how protocols
    are written. What each animal actually received is on its DosingEvent, not here.
    """

    class Route(models.TextChoices):
        PO = "po", "Oral gavage (PO)"
        IP = "ip", "Intraperitoneal (IP)"
        IV = "iv", "Intravenous (IV)"
        SC = "sc", "Subcutaneous (SC)"
        IM = "im", "Intramuscular (IM)"
        TOPICAL = "topical"
        DIET = "diet", "In diet or water"
        NONE = "none", "No dosing"

    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE, related_name="groups")
    name = models.CharField(max_length=80, help_text="e.g. Vehicle, 10 mg/kg")
    code = models.CharField(max_length=12, blank=True,
                            help_text="Blinded label shown in place of the name, e.g. A, B, C")
    is_control = models.BooleanField(default=False)
    treatment = models.CharField(max_length=120, blank=True, help_text="Compound or intervention")
    dose = models.FloatField(null=True, blank=True)
    dose_units = models.CharField(max_length=20, blank=True, default="mg/kg")
    route = models.CharField(max_length=10, choices=Route.choices, default=Route.NONE)
    vehicle = models.CharField(max_length=120, blank=True, help_text="e.g. 0.5% methylcellulose")
    schedule = models.CharField(max_length=120, blank=True, help_text="e.g. single dose; QD x 5")
    target_n = models.PositiveSmallIntegerField(default=0, help_text="Planned animals per group")
    position = models.PositiveSmallIntegerField(default=0, help_text="Display order")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["position", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["experiment", "name"], name="uniq_group_name"),
            models.UniqueConstraint(fields=["experiment", "code"], name="uniq_group_code",
                                    condition=~Q(code="")),
            models.CheckConstraint(condition=Q(dose__isnull=True) | Q(dose__gte=0),
                                   name="group_dose_not_negative"),
        ]

    def __str__(self):
        return f"{self.experiment.code} {self.name}"

    @property
    def label(self) -> str:
        """What to show: the blinded code while the study is blinded, otherwise the name."""
        return self.code if (self.experiment.blinded and self.code) else self.name


class Assignment(Stamped):
    """One animal in one study.

    Excluded animals keep their row: a study has to be able to say how many were dropped and why,
    so this is never deleted. `uniq_active_assignment` stops the same animal being enrolled twice
    in one study while it is still on study; a re-enrollment after exclusion is allowed.
    """

    class Status(models.TextChoices):
        ASSIGNED = "assigned"               # on study
        COMPLETED = "completed"             # finished its part
        EXCLUDED = "excluded"               # dropped; reason required

    experiment = models.ForeignKey(Experiment, on_delete=models.PROTECT, related_name="assignments")
    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="assignments")
    mouse = models.ForeignKey(Mouse, on_delete=models.PROTECT, related_name="study_assignments")
    assigned_on = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ASSIGNED)
    ended_on = models.DateField(null=True, blank=True)
    exclusion_reason = models.CharField(max_length=200, blank=True)
    animal_label = models.CharField(max_length=20, blank=True,
                                    help_text="Study-local label, e.g. 1-1, when cages are blinded")
    baseline_weight_g = models.FloatField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["group__position", "animal_label", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["experiment", "mouse"], name="uniq_active_assignment",
                                    condition=Q(status="assigned")),
            models.CheckConstraint(condition=~Q(status="excluded") | ~Q(exclusion_reason=""),
                                   name="excluded_assignment_has_reason"),
            models.CheckConstraint(condition=Q(status="assigned") | Q(ended_on__isnull=False),
                                   name="ended_assignment_has_date"),
        ]
        indexes = [models.Index(fields=["experiment", "status"]), models.Index(fields=["mouse"])]

    def __str__(self):
        return f"{self.mouse} in {self.group}"


class Timepoint(Stamped):
    """A planned collection, as an offset from the dose: "4 h after dose".

    Stored as minutes so sub-hour PK points (15 min, 30 min) are exact. The wall-clock time is
    worked out per animal from the dose it was actually given, never stored here.
    """

    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE, related_name="timepoints")
    label = models.CharField(max_length=30, help_text="e.g. 4 h, 24 h, pre-dose")
    minutes_after_dose = models.IntegerField(help_text="Negative for pre-dose baselines")
    position = models.PositiveSmallIntegerField(default=0)
    terminal = models.BooleanField(default=False, help_text="Animals are euthanized at this point")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["minutes_after_dose", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["experiment", "label"], name="uniq_timepoint_label"),
        ]

    def __str__(self):
        return f"{self.experiment.code} {self.label}"


class DosingEvent(Stamped):
    """A dose actually given to one animal, at a real clock time.

    The amount given is recorded as well as the group's intended dose: they differ when an animal
    is dosed by weight, and the analysis needs what went in, not what was planned.
    """

    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name="doses")
    given_at = models.DateTimeField(help_text="When the dose was given; timepoints count from here")
    amount = models.FloatField(null=True, blank=True, help_text="Dose given, in the group's units")
    units = models.CharField(max_length=20, blank=True)
    route = models.CharField(max_length=10, choices=Group.Route.choices, blank=True)
    volume_ml = models.FloatField(null=True, blank=True)
    body_weight_g = models.FloatField(null=True, blank=True, help_text="Weight used to work out the dose")
    sequence = models.PositiveSmallIntegerField(default=1, help_text="1 for the first dose, 2 for the next")
    given_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["given_at", "pk"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__isnull=True) | Q(amount__gte=0),
                                   name="dose_amount_not_negative"),
            models.CheckConstraint(condition=Q(volume_ml__isnull=True) | Q(volume_ml__gt=0),
                                   name="dose_volume_positive"),
        ]
        indexes = [models.Index(fields=["assignment", "given_at"])]

    def __str__(self):
        return f"{self.assignment.mouse} dose {self.sequence} at {self.given_at:%Y-%m-%d %H:%M}"


# ── storage: freezer > rack > box > position ────────────────────────────────

class Freezer(Stamped):
    """A freezer is facility furniture, not a workspace's property.

    One -80 serves whoever is in the room, and a box in it holds mouse plasma next to rat plasma
    because that is how a lab actually works. So a freezer has an owning workspace, which is the
    one responsible for it, plus the workspaces it is shared with; members of any of them can see
    it and store samples in it. Each sample keeps its own workspace, so a shared box can hold
    samples from several species and every sample still belongs to exactly one of them.
    """

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="freezers",
                            help_text="The workspace that looks after this freezer")
    shared_with = models.ManyToManyField(Lab, blank=True, related_name="shared_freezers",
                                         help_text="Other workspaces that may store samples here")
    name = models.CharField(max_length=60, help_text="e.g. -80 #3")
    temperature_c = models.IntegerField(null=True, blank=True, help_text="e.g. -80, -20, 4")
    location = models.CharField(max_length=120, blank=True, help_text="Room or building")

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["lab", "name"], name="uniq_freezer_name")]

    def __str__(self):
        return self.name

    def labs_allowed(self) -> set[int]:
        """Every workspace that may store a sample here: the owner and anyone shared with."""
        return {self.lab_id, *self.shared_with.values_list("pk", flat=True)}


class Rack(Stamped):
    freezer = models.ForeignKey(Freezer, on_delete=models.PROTECT, related_name="racks")
    name = models.CharField(max_length=60, help_text="Shelf, rack, or tower")

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["freezer", "name"], name="uniq_rack_name")]

    def __str__(self):
        return f"{self.freezer} / {self.name}"


class Box(Stamped):
    """A grid of positions. Positions aren't rows in the database: a sample names the one it fills,
    and a unique constraint keeps two samples out of the same place."""

    rack = models.ForeignKey(Rack, on_delete=models.PROTECT, related_name="boxes")
    name = models.CharField(max_length=60)
    rows = models.PositiveSmallIntegerField(default=9, help_text="Grid height, e.g. 9 for a 9x9 box")
    columns = models.PositiveSmallIntegerField(default=9)
    contents = models.CharField(max_length=120, blank=True, help_text="What this box is for")

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "boxes"
        constraints = [
            models.UniqueConstraint(fields=["rack", "name"], name="uniq_box_name"),
            models.CheckConstraint(condition=Q(rows__gt=0) & Q(columns__gt=0), name="box_has_a_grid"),
        ]

    def __str__(self):
        return f"{self.rack} / {self.name}"

    @property
    def capacity(self) -> int:
        return self.rows * self.columns

    def position_exists(self, position: str) -> bool:
        """True if "B7" names a square inside this box's grid."""
        position = (position or "").strip().upper()
        if len(position) < 2 or not position[0].isalpha() or not position[1:].isdigit():
            return False
        row, column = ord(position[0]) - ord("A") + 1, int(position[1:])
        return 1 <= row <= self.rows and 1 <= column <= self.columns


class Sample(Stamped):
    """Something taken from an animal, and where it is now.

    It keeps its own lab FK rather than reaching through the mouse: samples outlive studies, and a
    query for "everything in this freezer" shouldn't have to join four tables to find the lab.
    """

    class Preservation(models.TextChoices):
        SNAP_FROZEN = "snap_frozen", "Snap frozen"
        FIXED = "fixed", "Fixed (e.g. formalin)"
        RNALATER = "rnalater", "RNAlater"
        FRESH = "fresh"
        EMBEDDED = "embedded", "Paraffin or OCT"
        OTHER = "other"

    class Status(models.TextChoices):
        STORED = "stored"
        USED_UP = "used_up", "Used up"
        DISCARDED = "discarded"
        SHIPPED = "shipped"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="samples")
    uid = models.CharField("sample ID", max_length=40)
    barcode = models.CharField(max_length=40, blank=True)
    mouse = models.ForeignKey(Mouse, on_delete=models.PROTECT, related_name="samples")
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="samples", help_text="The study this was taken for")
    timepoint = models.ForeignKey(Timepoint, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="samples")
    dose = models.ForeignKey(DosingEvent, on_delete=models.PROTECT, null=True, blank=True,
                             related_name="samples", help_text="The dose this timepoint counts from")
    tissue = models.CharField(max_length=60, help_text="e.g. plasma, liver, jejunum")
    collected_at = models.DateTimeField()
    preservation = models.CharField(max_length=12, choices=Preservation.choices,
                                    default=Preservation.SNAP_FROZEN)
    amount = models.FloatField(null=True, blank=True)
    amount_units = models.CharField(max_length=12, blank=True, help_text="e.g. uL, mg")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STORED)
    box = models.ForeignKey(Box, on_delete=models.PROTECT, null=True, blank=True, related_name="samples")
    position = models.CharField(max_length=8, blank=True, help_text="Square in the box, e.g. B7")
    collected_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-collected_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["lab", "uid"], name="uniq_sample_uid"),
            # One sample per square. Freed when a sample is used up or moved out (box set to null).
            models.UniqueConstraint(fields=["box", "position"], name="uniq_sample_position",
                                    condition=Q(box__isnull=False) & ~Q(position="")),
            models.CheckConstraint(condition=Q(box__isnull=True) | ~Q(position=""),
                                   name="stored_sample_has_a_position"),
        ]
        indexes = [models.Index(fields=["lab", "status"]), models.Index(fields=["mouse"]),
                   models.Index(fields=["assignment", "tissue"])]

    def __str__(self):
        return self.uid

    @property
    def location(self) -> str:
        return f"{self.box} {self.position}" if self.box_id else "not stored"

    def minutes_after_dose(self) -> float | None:
        """How long after its dose this was actually taken — what the analysis uses, not the plan."""
        if self.dose_id is None:
            return None
        return (self.collected_at - self.dose.given_at).total_seconds() / 60


class HistologyPrep(Stamped):
    """A sample on its way to a slide.

    Separate from Sample on purpose. Most samples never see a microtome, and the ones that do carry
    a second life of their own: hours in fixative, a cassette, a block, a list of stains. Hanging
    all of that on Sample would put eight blank columns on every tube of plasma in the lab.

    One prep per sample. A sample split into two cassettes is two samples — that is also how the
    freezer and the slide drawer see it, so the records agree.

    The timestamps are what a pathologist asks about first: tissue left too long in formalin masks
    antigens, and nothing recovers that afterwards. The app records the clock; it does not tell
    anyone what the right window is, because that depends on the stain and the antibody.
    """

    class Stage(models.TextChoices):
        IN_FIXATIVE = "in_fixative", "In fixative"
        PROCESSING = "processing", "Processing"
        EMBEDDED = "embedded", "Embedded in a block"
        SECTIONED = "sectioned", "Sectioned"
        STAINED = "stained", "Stained"

    class Fixative(models.TextChoices):
        NBF = "nbf", "10% neutral buffered formalin"
        PFA = "pfa", "4% paraformaldehyde"
        BOUIN = "bouin", "Bouin's"
        ZINC = "zinc", "Zinc formalin"
        ETHANOL = "ethanol", "70% ethanol"
        OTHER = "other", "Other"

    class Medium(models.TextChoices):
        PARAFFIN = "paraffin", "Paraffin (FFPE)"
        OCT = "oct", "OCT, frozen section"
        RESIN = "resin", "Resin"
        NONE = "none", "Not embedded yet"

    sample = models.OneToOneField(Sample, on_delete=models.PROTECT, related_name="histology")
    stage = models.CharField(max_length=12, choices=Stage.choices, default=Stage.IN_FIXATIVE)
    fixative = models.CharField(max_length=10, choices=Fixative.choices, default=Fixative.NBF)
    fixative_other = models.CharField(max_length=60, blank=True,
                                      help_text="Named when the fixative is 'Other'")
    into_fixative_at = models.DateTimeField(help_text="When the tissue went into fixative")
    out_of_fixative_at = models.DateTimeField(null=True, blank=True,
                                              help_text="When it came out, into alcohol or buffer")
    medium = models.CharField(max_length=10, choices=Medium.choices, default=Medium.NONE)
    cassette = models.CharField(max_length=30, blank=True, help_text="Cassette label")
    block = models.CharField(max_length=30, blank=True, help_text="Block number, once embedded")
    orientation = models.CharField(max_length=60, blank=True,
                                   help_text="How it was laid in the cassette, e.g. 'cut face down'")
    stains = models.CharField(max_length=200, blank=True,
                              help_text="Comma separated, e.g. H&E, Masson's trichrome")
    sections_cut = models.PositiveSmallIntegerField(null=True, blank=True)
    section_microns = models.FloatField(null=True, blank=True)
    requested_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-into_fixative_at", "pk"]
        verbose_name = "histology prep"
        verbose_name_plural = "histology preps"
        indexes = [models.Index(fields=["stage"])]

    def __str__(self):
        return f"{self.sample.uid} ({self.get_stage_display().lower()})"

    @property
    def fixative_label(self) -> str:
        if self.fixative == self.Fixative.OTHER:
            return self.fixative_other or "other fixative"
        return self.get_fixative_display()

    def hours_in_fixative(self) -> float | None:
        """Hours between going in and coming out; None while it is still in.

        Deliberately not clamped and not judged. A number out of the usual range is information,
        and the person reading the record is the one who decides what it means for their stain.
        """
        if self.out_of_fixative_at is None:
            return None
        return (self.out_of_fixative_at - self.into_fixative_at).total_seconds() / 3600

    def stain_list(self) -> list[str]:
        return [s.strip() for s in self.stains.split(",") if s.strip()]


class AssaySession(Stamped):
    """One run of a challenge test across a study's animals — a GTT, an ITT.

    A session exists because the readings in a tolerance test only mean something together. A
    glucose of 320 mg/dL is uninterpretable; 320 at t=30 after 2 g/kg glucose following a 6 hour
    fast is a result. The fast, the challenge and the route are properties of the session rather
    than of each reading, so they are recorded once and cannot disagree between timepoints.

    The study owns the session, not the animal: every animal on the study is read in the same run,
    and that shared clock is what makes the curves comparable.
    """

    class Kind(models.TextChoices):
        GTT = "gtt", "Glucose tolerance test"
        ITT = "itt", "Insulin tolerance test"
        PTT = "ptt", "Pyruvate tolerance test"
        MEAL = "meal", "Meal tolerance test"
        OTHER = "other", "Other challenge"

    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE,
                                   related_name="assay_sessions")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.GTT)
    label = models.CharField(max_length=60, blank=True,
                             help_text="e.g. 'GTT week 8'; the kind and date are used if blank")
    performed_on = models.DateField()
    fast_hours = models.FloatField(null=True, blank=True,
                                   help_text="Hours fasted before the challenge")
    challenge_dose = models.FloatField(null=True, blank=True)
    challenge_units = models.CharField(max_length=20, blank=True, default="g/kg")
    route = models.CharField(max_length=10, choices=Group.Route.choices, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["performed_on", "pk"]
        indexes = [models.Index(fields=["experiment", "performed_on"])]

    def __str__(self):
        return self.label or f"{self.get_kind_display()} {self.performed_on}"

    @property
    def title(self) -> str:
        return str(self)


class Measurement(Stamped):
    """One number read from one animal on one day.

    Everything a metabolic study collects fits here: a daily body weight, a food intake, a glucose
    at t=30 in a tolerance test, an ALT at necropsy. What separates them is the measure's shape
    (see measures.py), the session a curve belongs to, and the minutes within it.

    Tied to the Assignment rather than the Mouse on purpose. A number recorded during a study
    belongs to that study: the same animal could be on another study later, and a body weight
    curve that silently merged two studies would be worse than no curve.

    Values are not range-checked. A glucose of 600 is a finding, not a typo to reject, and an app
    that refuses to record what the meter said teaches people to write it on their hand instead.
    """

    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT,
                                   related_name="measurements")
    measure = models.CharField(max_length=30, help_text="A key from measures.CATALOGUE, or your own")
    value = models.FloatField()
    units = models.CharField(max_length=16, blank=True)
    recorded_on = models.DateField()
    session = models.ForeignKey(AssaySession, on_delete=models.CASCADE, null=True, blank=True,
                                related_name="measurements")
    minutes = models.IntegerField(null=True, blank=True,
                                  help_text="Minutes after the challenge, inside a session")
    recorded_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["recorded_on", "minutes", "pk"]
        constraints = [
            # One reading per animal per measure per day, outside a session. Weighing an animal
            # twice on one day is a correction, not a second data point, so the service overwrites
            # rather than letting two values sit in the same place on a chart.
            models.UniqueConstraint(fields=["assignment", "measure", "recorded_on"],
                                    condition=Q(session__isnull=True),
                                    name="uniq_daily_measurement"),
            # Inside a session, one reading per timepoint.
            models.UniqueConstraint(fields=["assignment", "session", "measure", "minutes"],
                                    condition=Q(session__isnull=False),
                                    name="uniq_session_measurement"),
            models.CheckConstraint(condition=Q(session__isnull=True) | Q(minutes__isnull=False),
                                   name="session_measurement_has_minutes"),
        ]
        indexes = [
            models.Index(fields=["assignment", "measure"]),
            models.Index(fields=["session", "measure"]),
        ]

    def __str__(self):
        return f"{self.assignment.mouse.uid} {self.measure} {self.value}{self.units}"


class CollectionSchema(Stamped):
    """A named set of tissues to take, so a necropsy is one choice rather than twelve.

    The thing this protects against is drift. When each person ticks their own list, one study
    ends up with "left kidney" and "kidney (L)" and a third with both kidneys in one tube, and
    nobody notices until the analysis. A schema is the lab writing down what "the standard
    necropsy" means, once.

    Items are stored as JSON rather than rows because a schema is a template, not a record: it is
    read when someone starts collecting, copied into real Samples, and then has no further say.
    Editing a schema must never reach back and change samples already in a freezer.
    """
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="collection_schemas")
    name = models.CharField(max_length=80)
    purpose = models.CharField(max_length=160, blank=True,
                               help_text="What it is for, e.g. metabolic necropsy, tumour study")
    items = models.JSONField(default=list, help_text='[{"tissue": "liver", "preservation": "snap_frozen"}]')
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["lab", "name"], name="one_schema_name_per_lab")]

    def __str__(self):
        return self.name

    @property
    def tissue_count(self) -> int:
        return len(self.items or [])

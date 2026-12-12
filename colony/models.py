"""
Colony data model.

The spine of the schema is a loop:  Mating -> Litter -> Mouse (pups) -> Mating ...

Design decisions worth keeping:
* A mouse's location (Cage) is separate from its breeding role (MatingMember):
  pregnant dams get moved to give birth, males get rotated, but the litter still
  belongs to the mating.
* Pups exist only as counts on a Litter until they are weaned and identified.
* Mice are never deleted. They exit (dead, euthanized, transferred, missing)
  with a date and reason, which keeps pedigrees and protocol counts intact.
* Genotypes are canonical strings per locus, validated against each locus's
  allele vocabulary (see colony_core.genetics for the notation).
* Every change goes through colony.services and is recorded as an Event.
"""

from __future__ import annotations

from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from colony_core import genetics
from colony_core import species as species_table
from colony_core.policy import ColonyPolicy

USER = settings.AUTH_USER_MODEL


class Stamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


# ── tenancy ─────────────────────────────────────────────────────────────────

class Lab(Stamped):
    """A workspace: one species, its animals, and the people assigned to it.

    A lab account normally has one per species — mice in one, rats in another — so that someone
    who works on mice but not rats simply has a Membership of the mouse workspace and sees nothing
    of the other. The separation is the same one that already keeps two labs apart.
    """

    name = models.CharField(max_length=120, unique=True)
    species = models.CharField(max_length=12, choices=species_table.CHOICES,
                               default=species_table.DEFAULT.key,
                               help_text="What lives in this workspace. Changes the husbandry "
                                         "defaults and which research sources can answer.")
    id_prefix = models.CharField(max_length=8, default="M", help_text="Prefix for generated animal IDs")
    config = models.JSONField(default=dict, blank=True,
                              help_text='Lab settings, e.g. {"policy": {"wean_age_days": 21}}')

    def __str__(self):
        return self.name

    @property
    def species_info(self) -> species_table.Species:
        return species_table.get(self.species)

    @property
    def policy(self) -> ColonyPolicy:
        """Species defaults first, then this lab's own overrides on top."""
        defaults = dict(self.species_info.policy)
        defaults.update(self.config.get("policy") or {})
        return ColonyPolicy.from_overrides(defaults)

    def clean(self):
        try:
            ColonyPolicy.from_overrides(self.config.get("policy"))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"config": str(exc)}) from None


class Membership(Stamped):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"                    # users and lab configuration
        MANAGER = "manager", "Colony manager"       # strains, loci, protocols, corrections
        MEMBER = "member", "Member"                 # day-to-day workflows
        VIEWER = "viewer", "Viewer"                 # read-only

    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="memberships")
    lab = models.ForeignKey(Lab, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "lab"], name="uniq_membership")]

    def __str__(self):
        return f"{self.user} @ {self.lab} ({self.role})"


class Counter(models.Model):
    """Per-lab sequences behind human-readable IDs (mice, cages, matings, litters)."""
    lab = models.ForeignKey(Lab, on_delete=models.CASCADE)
    key = models.CharField(max_length=30)
    value = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["lab", "key"], name="uniq_counter")]


# ── compliance and facility ─────────────────────────────────────────────────

class Protocol(Stamped):
    """IACUC protocol. Mice are assigned to one; assignments count toward animal_limit."""
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="protocols")
    number = models.CharField(max_length=40)
    title = models.CharField(max_length=200, blank=True)
    approved_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True)
    animal_limit = models.PositiveIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["lab", "number"], name="uniq_protocol")]

    def __str__(self):
        return self.number

    def is_expired(self, on: date | None = None) -> bool:
        return bool(self.expires_on and self.expires_on < (on or timezone.localdate()))


class Room(Stamped):
    """Facility rooms are shared by all labs."""
    name = models.CharField(max_length=60, unique=True)
    building = models.CharField(max_length=60, blank=True)
    per_diem_rate = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                        help_text="Charge per cage per day")

    def __str__(self):
        return self.name


class Rack(Stamped):
    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="racks")
    name = models.CharField(max_length=40)
    rows = models.PositiveSmallIntegerField(default=7)
    columns = models.PositiveSmallIntegerField(default=10)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["room", "name"], name="uniq_rack")]

    def __str__(self):
        return f"{self.room}/{self.name}"


class Cage(Stamped):
    class Kind(models.TextChoices):
        HOLDING = "holding"
        BREEDING = "breeding"
        WEANING = "weaning"
        EXPERIMENTAL = "experimental"
        QUARANTINE = "quarantine"

    class Status(models.TextChoices):
        ACTIVE = "active"
        CLOSED = "closed"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="cages")
    barcode = models.CharField(max_length=40, help_text="Cage card ID; encode it in the card's QR code")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.HOLDING)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    rack = models.ForeignKey(Rack, on_delete=models.SET_NULL, null=True, blank=True, related_name="cages")
    position = models.CharField(max_length=8, blank=True, help_text="Slot on the rack, e.g. C4")
    protocol = models.ForeignKey(Protocol, on_delete=models.PROTECT, null=True, blank=True, related_name="cages")
    cost_center = models.CharField(max_length=40, blank=True)
    max_occupancy = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Blank = lab policy")
    opened_on = models.DateField(default=timezone.localdate)
    closed_on = models.DateField(null=True, blank=True)
    extra = models.JSONField(default=dict, blank=True, help_text="Custom fields")
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lab", "barcode"], name="uniq_cage_barcode"),
            models.CheckConstraint(condition=Q(status="active") | Q(closed_on__isnull=False),
                                   name="closed_cage_has_date"),
        ]
        indexes = [models.Index(fields=["lab", "status"])]

    def __str__(self):
        return self.barcode

    def residents(self):
        return self.mice.filter(status=Mouse.Status.ALIVE)

    def capacity(self) -> int:
        return self.max_occupancy or self.lab.policy.max_adults_per_cage


# ── genetics ────────────────────────────────────────────────────────────────

class Strain(Stamped):
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="strains")
    name = models.CharField(max_length=200, help_text="Official nomenclature, e.g. B6.Cg-Tg(CAG-cre/Esr1*)5Amc/J")
    common_name = models.CharField(max_length=80, blank=True)
    background = models.CharField(max_length=80, blank=True, help_text="Recipient inbred strain, e.g. C57BL/6J")
    is_inbred = models.BooleanField(default=False, help_text="Parental inbred stock (wild type at your loci)")
    source_id = models.CharField(max_length=60, blank=True, help_text="Vendor stock number or MGI ID")
    loci = models.ManyToManyField("Locus", blank=True, related_name="strains", help_text="Loci to genotype")
    weaned_per_litter = models.FloatField(null=True, blank=True, help_text="Observed average, for planning")
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["lab", "name"], name="uniq_strain")]

    def __str__(self):
        return self.common_name or self.name


class Locus(Stamped):
    class Inheritance(models.TextChoices):   # values mirror colony_core.genetics.Inheritance
        AUTOSOMAL = "autosomal"
        X_LINKED = "x_linked", "X-linked"
        Y_LINKED = "y_linked", "Y-linked"
        MITOCHONDRIAL = "mitochondrial"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="loci")
    symbol = models.CharField(max_length=120, help_text="Gene or transgene, e.g. Dele1 or Tg(CAG-cre/Esr1*)5Amc")
    label = models.CharField(max_length=30, blank=True, help_text="Short display name, e.g. CreER")
    inheritance = models.CharField(max_length=14, choices=Inheritance.choices, default=Inheritance.AUTOSOMAL)
    chromosome = models.CharField(max_length=4, blank=True)
    position_cm = models.FloatField(null=True, blank=True)
    assay = models.TextField(blank=True, help_text="Primers, expected bands, protocol link")

    class Meta:
        verbose_name_plural = "loci"
        constraints = [models.UniqueConstraint(fields=["lab", "symbol"], name="uniq_locus")]

    def __str__(self):
        return self.label or self.symbol

    def as_core(self) -> genetics.Locus:
        return genetics.Locus(self.symbol, genetics.Inheritance(self.inheritance),
                              self.chromosome or None, self.position_cm)


class Allele(Stamped):
    """Controlled vocabulary: the tokens allowed in genotype strings for a locus."""
    locus = models.ForeignKey(Locus, on_delete=models.CASCADE, related_name="alleles")
    symbol = models.CharField(max_length=30, help_text="Token used in genotypes: +, fl, del, Tg, 0")
    name = models.CharField(max_length=200, blank=True, help_text="Full allele, e.g. Gene<tm1c(EUCOMM)Wtsi>")
    is_wild_type = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["locus", "symbol"], name="uniq_allele")]

    def __str__(self):
        return f"{self.locus.symbol}<{self.symbol}>"


# ── animals ─────────────────────────────────────────────────────────────────

class Mouse(Stamped):
    class Sex(models.TextChoices):
        MALE = "M", "Male"
        FEMALE = "F", "Female"
        UNKNOWN = "U", "Unknown"

    class Status(models.TextChoices):
        ALIVE = "alive"
        DEAD = "dead", "Found dead"
        EUTHANIZED = "euthanized"
        TRANSFERRED = "transferred"
        MISSING = "missing"

    class Origin(models.TextChoices):
        BRED = "bred", "Bred in colony"
        VENDOR = "vendor"
        IMPORTED = "imported", "Imported from another institution"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="mice")
    uid = models.CharField("ID", max_length=30)
    ear_tag = models.CharField(max_length=30, blank=True, help_text="Ear tag, punch code, toe clip, or RFID")
    sex = models.CharField(max_length=1, choices=Sex.choices, default=Sex.UNKNOWN)
    dob = models.DateField("date of birth", null=True, blank=True)
    strain = models.ForeignKey(Strain, on_delete=models.PROTECT, null=True, blank=True, related_name="mice")
    generation = models.CharField(max_length=12, blank=True, help_text="e.g. F2, N6, N10F3")
    litter = models.ForeignKey("Litter", on_delete=models.PROTECT, null=True, blank=True, related_name="pups")
    sire = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="sired")
    dam = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="mothered")
    cage = models.ForeignKey(Cage, on_delete=models.PROTECT, null=True, blank=True, related_name="mice")
    protocol = models.ForeignKey(Protocol, on_delete=models.PROTECT, null=True, blank=True, related_name="mice")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ALIVE)
    exit_date = models.DateField(null=True, blank=True)
    exit_reason = models.CharField(max_length=200, blank=True)
    origin = models.CharField(max_length=10, choices=Origin.choices, default=Origin.BRED)
    source = models.CharField(max_length=120, blank=True, help_text="Vendor or institution, for founders")
    extra = models.JSONField(default=dict, blank=True, help_text="Custom fields")
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = "mice"
        constraints = [
            models.UniqueConstraint(fields=["lab", "uid"], name="uniq_mouse_uid"),
            models.CheckConstraint(condition=Q(status="alive") | Q(exit_date__isnull=False),
                                   name="exited_mouse_has_date"),
        ]
        indexes = [models.Index(fields=["lab", "status"]), models.Index(fields=["cage", "status"])]

    def __str__(self):
        return self.uid

    def age_days(self, on: date | None = None) -> int | None:
        return None if self.dob is None else ((on or timezone.localdate()) - self.dob).days

    def genotype_map(self, include_pending: bool = False) -> dict[str, str]:
        """{locus symbol: genotype} for resolved genotypes (and pending ones as "")."""
        rows = self.genotypes.select_related("locus")
        if not include_pending:
            rows = rows.exclude(status=Genotype.Status.PENDING)
        return {g.locus.symbol: g.value for g in rows}


class Genotype(Stamped):
    class Status(models.TextChoices):
        PENDING = "pending"                                  # sample taken, awaiting a result
        CONFIRMED = "confirmed"                              # assayed
        INFERRED = "inferred", "Inferred from parents"       # determined by the cross, no PCR needed

    mouse = models.ForeignKey(Mouse, on_delete=models.CASCADE, related_name="genotypes")
    locus = models.ForeignKey(Locus, on_delete=models.PROTECT, related_name="genotypes")
    value = models.CharField(max_length=60, blank=True, help_text="Canonical genotype, e.g. fl/+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    method = models.CharField(max_length=40, blank=True, help_text="PCR, qPCR, sequencing, parents, reported")
    sample_id = models.CharField(max_length=40, blank=True)
    assayed_on = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["mouse", "locus"], name="uniq_genotype"),
            models.CheckConstraint(condition=Q(status="pending") | ~Q(value=""), name="resolved_genotype_has_value"),
        ]

    def __str__(self):
        return f"{self.mouse} {self.locus}: {self.value or 'pending'}"


# ── breeding ────────────────────────────────────────────────────────────────

class Mating(Stamped):
    class Kind(models.TextChoices):
        PAIR = "pair"
        TRIO = "trio"
        HAREM = "harem"
        TIMED = "timed", "Timed mating"

    class Status(models.TextChoices):
        ACTIVE = "active"
        ENDED = "ended"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="matings")
    code = models.CharField(max_length=20)
    cage = models.ForeignKey(Cage, on_delete=models.PROTECT, related_name="matings")
    kind = models.CharField(max_length=6, choices=Kind.choices, default=Kind.PAIR)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.ACTIVE)
    setup_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    strain_produced = models.ForeignKey(Strain, on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="matings", help_text="Line the pups belong to")
    purpose = models.CharField(max_length=120, blank=True, help_text="maintenance, expansion, experimental cohort")
    plug_date = models.DateField(null=True, blank=True, help_text="Timed matings: E0.5")
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lab", "code"], name="uniq_mating_code"),
            models.CheckConstraint(condition=Q(end_date__isnull=True) | Q(end_date__gte=F("setup_date")),
                                   name="mating_ends_after_setup"),
        ]
        indexes = [models.Index(fields=["lab", "status"])]

    def __str__(self):
        return self.code

    def breeders(self, role: str) -> list[Mouse]:
        """Every mouse that has served in this role, including ones that have left (each listed once)."""
        seen: dict[int, Mouse] = {}
        for member in self.members.filter(role=role).select_related("mouse__strain").order_by("joined_on", "pk"):
            seen.setdefault(member.mouse_id, member.mouse)
        return list(seen.values())

    def current(self, role: str) -> list[Mouse]:
        """Breeders in this role who are in the cage now. A breeding cage may have no male at the moment."""
        return [m.mouse for m in self.members.filter(role=role, left_on__isnull=True).select_related("mouse__strain")]


class MatingMember(models.Model):
    class Role(models.TextChoices):
        SIRE = "sire"
        DAM = "dam"

    mating = models.ForeignKey(Mating, on_delete=models.CASCADE, related_name="members")
    mouse = models.ForeignKey(Mouse, on_delete=models.PROTECT, related_name="mating_memberships")
    role = models.CharField(max_length=4, choices=Role.choices)
    joined_on = models.DateField()
    left_on = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            # A male rotated between breeding cages can rejoin a mating later, so (mating, mouse) repeats;
            # the database itself guarantees a mouse is an active breeder in one mating at most
            models.UniqueConstraint(fields=["mouse"], condition=Q(left_on__isnull=True),
                                    name="one_active_mating_per_mouse"),
        ]

    def __str__(self):
        return f"{self.mating}: {self.role} {self.mouse}"


class Litter(Stamped):
    class Status(models.TextChoices):
        NURSING = "nursing"
        WEANED = "weaned"
        LOST = "lost", "Lost or culled before weaning"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="litters")
    code = models.CharField(max_length=20)
    mating = models.ForeignKey(Mating, on_delete=models.PROTECT, related_name="litters")
    sire = models.ForeignKey(Mouse, on_delete=models.PROTECT, null=True, blank=True, related_name="litters_sired",
                             help_text="The male in the cage at conception; empty while paternity is uncertain")
    dam = models.ForeignKey(Mouse, on_delete=models.PROTECT, null=True, blank=True, related_name="litters_born",
                            help_text="Blank when a trio's dam is ambiguous")
    birth_date = models.DateField()
    born_total = models.PositiveSmallIntegerField()
    born_alive = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.NURSING)
    weaned_on = models.DateField(null=True, blank=True)
    weaned_count = models.PositiveSmallIntegerField(null=True, blank=True)
    paternity_uncertain = models.BooleanField(
        default=False, help_text="Born too soon after pairing: the dam may have been pregnant already. "
                                 "Pups wean without a sire or inferred genotypes until paternity is confirmed.")
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lab", "code"], name="uniq_litter_code"),
            models.CheckConstraint(condition=Q(born_alive__lte=F("born_total")), name="alive_within_total"),
            models.CheckConstraint(condition=Q(weaned_count__isnull=True) | Q(weaned_count__lte=F("born_alive")),
                                   name="weaned_within_alive"),
        ]
        indexes = [models.Index(fields=["lab", "status"])]

    def __str__(self):
        return self.code

    def age_days(self, on: date | None = None) -> int:
        return ((on or timezone.localdate()) - self.birth_date).days


class Observation(Stamped):
    """Weights, health checks, procedures, free-text notes: a time series per mouse."""
    class Kind(models.TextChoices):
        WEIGHT = "weight"
        HEALTH = "health"
        PROCEDURE = "procedure"
        NOTE = "note"

    mouse = models.ForeignKey(Mouse, on_delete=models.CASCADE, related_name="observations")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    observed_on = models.DateField(default=timezone.localdate)
    value = models.FloatField(null=True, blank=True)
    unit = models.CharField(max_length=12, blank=True)
    text = models.TextField(blank=True)
    recorded_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True)


# ── audit, alerts, customization ────────────────────────────────────────────

class Event(models.Model):
    """Append-only domain event log: audit trail, timelines, and the add-on hook."""
    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=60, db_index=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    effective_date = models.DateField(null=True, blank=True, help_text="When it happened in the colony")
    actor = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True)
    mouse = models.ForeignKey(Mouse, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    cage = models.ForeignKey(Cage, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    mating = models.ForeignKey(Mating, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    litter = models.ForeignKey(Litter, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [models.Index(fields=["lab", "kind", "occurred_at"])]

    def __str__(self):
        return f"{self.kind} @ {self.occurred_at:%Y-%m-%d %H:%M}"


class Task(Stamped):
    """A condition that needs a person (wean this litter, close that cage), kept in sync by rules."""
    class Status(models.TextChoices):
        OPEN = "open"
        DONE = "done"
        DISMISSED = "dismissed"

    class Priority(models.IntegerChoices):
        LOW = 1
        NORMAL = 2
        HIGH = 3
        URGENT = 4

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="tasks")
    rule = models.CharField(max_length=40, db_index=True)
    key = models.CharField(max_length=120, help_text="Stable identity of the condition, e.g. wean:42")
    title = models.CharField(max_length=200)
    detail = models.TextField(blank=True)
    due_on = models.DateField(null=True, blank=True)
    priority = models.PositiveSmallIntegerField(choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    snoozed_until = models.DateField(null=True, blank=True, help_text="Dismissed tasks stay quiet until then")
    resolved_at = models.DateTimeField(null=True, blank=True)
    auto_resolved = models.BooleanField(default=False)
    assigned_to = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True)
    mouse = models.ForeignKey(Mouse, on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks")
    cage = models.ForeignKey(Cage, on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks")
    mating = models.ForeignKey(Mating, on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks")
    litter = models.ForeignKey(Litter, on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks")

    class Meta:
        ordering = ["status", "-priority", "due_on", "pk"]  # pk: unique tiebreaker for stable pagination
        constraints = [models.UniqueConstraint(fields=["lab", "key"], condition=Q(status="open"),
                                               name="one_open_task_per_key")]
        indexes = [models.Index(fields=["lab", "status"])]

    def __str__(self):
        return self.title


class CustomField(Stamped):
    """Lab-defined fields kept in the `extra` JSON of mice or cages; no migration needed."""
    class Target(models.TextChoices):
        MOUSE = "mouse"
        CAGE = "cage"

    class Type(models.TextChoices):
        TEXT = "text"
        NUMBER = "number"
        DATE = "date"
        BOOLEAN = "boolean"
        CHOICE = "choice"

    lab = models.ForeignKey(Lab, on_delete=models.PROTECT, related_name="custom_fields")
    target = models.CharField(max_length=6, choices=Target.choices)
    key = models.SlugField(max_length=40)
    label = models.CharField(max_length=80)
    type = models.CharField(max_length=8, choices=Type.choices, default=Type.TEXT)
    options = models.JSONField(default=list, blank=True, help_text="Allowed values for choice fields")
    required = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["lab", "target", "key"], name="uniq_custom_field")]

    def __str__(self):
        return f"{self.target}.{self.key}"

"""
Mendelian genetics engine for mouse colonies.

Stdlib only, so it can be unit-tested in isolation and reused from a notebook,
a CLI, or any web framework.

Genotype notation (one string per locus, alleles separated by "/"):

    autosomal            fl/fl   fl/+   +/+          (order doesn't matter)
    random transgene     Tg/0 carrier, 0/0 non-carrier   ("0" = no insertion)
    X-linked             females Gfp/+ ; males Gfp/Y
    Y-linked             males carry one allele (e.g. Sry-x); females "-"
    mitochondrial        one haplotype per animal, inherited from the dam
    unresolved allele    "?"  e.g. Tg/? when PCR can't tell Tg/Tg from Tg/0
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from itertools import combinations, product
from typing import Callable, Iterable, Mapping, Union

MALE, FEMALE = "M", "F"
Y = "Y"            # the Y chromosome, written in male genotypes at X-linked loci
UNKNOWN = "?"      # allele the assay could not resolve
ABSENT = "-"       # no allele at this locus (females at Y-linked loci)
WILD_TYPE_LIKE = frozenset({"+", "wt", "WT", "0"})


class Inheritance(str, Enum):
    AUTOSOMAL = "autosomal"
    X_LINKED = "x_linked"
    Y_LINKED = "y_linked"
    MITOCHONDRIAL = "mitochondrial"


class GenotypeError(ValueError):
    """A genotype string is malformed or impossible for its locus and sex."""


@dataclass(frozen=True)
class Locus:
    symbol: str
    inheritance: Inheritance = Inheritance.AUTOSOMAL
    chromosome: str | None = None
    position_cm: float | None = None


Alleles = tuple[str, ...]
Want = Union[str, Iterable[str], Callable[[str], bool]]


# ── notation ────────────────────────────────────────────────────────────────

def _order(alleles: Iterable[str]) -> Alleles:
    """Canonical order: engineered alleles, then wild-type-like, then '?', with Y last."""
    return tuple(sorted(alleles, key=lambda a: (a == Y, a == UNKNOWN, a in WILD_TYPE_LIKE, a)))


def fmt(alleles: Alleles) -> str:
    return "/".join(alleles) if alleles else ABSENT


def normalize(genotype: str) -> str:
    """Canonical spelling without validation, for comparing genotype strings."""
    g = genotype.strip()
    if "/" not in g:
        return g or ABSENT
    return fmt(_order(part.strip() for part in g.split("/")))


def parse(genotype: str | None, locus: Locus, sex: str) -> Alleles:
    """Validate a genotype for a locus and sex; return its canonical allele tuple.

    `sex` may be "U" (unknown); at sex-linked loci it is then read off the genotype.
    """
    g = (genotype or "").strip()
    sym, inh = locus.symbol, locus.inheritance

    if inh is Inheritance.MITOCHONDRIAL:
        if not g or "/" in g or g == ABSENT:
            raise GenotypeError(f"{sym}: mitochondrial loci take one haplotype, got {genotype!r}")
        return (g,)

    if inh is Inheritance.Y_LINKED:
        if sex == FEMALE or (sex != MALE and g in ("", ABSENT)):
            if g not in ("", ABSENT):
                raise GenotypeError(f"{sym}: females carry no Y-linked allele")
            return ()
        if not g or "/" in g or g == ABSENT:
            raise GenotypeError(f"{sym}: males carry one Y-linked allele, got {genotype!r}")
        return (g,)

    parts = [p.strip() for p in g.split("/")]
    if len(parts) != 2 or not all(parts):
        raise GenotypeError(f"{sym}: expected two alleles like 'a/b', got {genotype!r}")

    if inh is Inheritance.X_LINKED and (sex == MALE or (sex != FEMALE and Y in parts)):
        if parts.count(Y) != 1:
            raise GenotypeError(f"{sym}: males are hemizygous at X-linked loci; write 'a/Y'")
        return (parts[0] if parts[1] == Y else parts[1], Y)
    if Y in parts:
        raise GenotypeError(f"{sym}: 'Y' only appears in male genotypes at X-linked loci")
    return _order(parts)


# ── transmission ────────────────────────────────────────────────────────────

def _transmit(locus: Locus, sire: Alleles, dam: Alleles, sex: str) -> dict[Alleles, Fraction]:
    """Offspring genotype distribution at one locus, given the offspring's sex."""
    out: dict[Alleles, Fraction] = defaultdict(Fraction)
    inh = locus.inheritance
    if inh is Inheritance.AUTOSOMAL:
        for a, b in product(sire, dam):
            out[_order((a, b))] += Fraction(1, 4)
    elif inh is Inheritance.X_LINKED:   # sons: dam's X + Y; daughters: sire's X + dam's X
        for x in dam:
            out[(x, Y) if sex == MALE else _order((sire[0], x))] += Fraction(1, 2)
    elif inh is Inheritance.Y_LINKED:
        out[sire if sex == MALE else ()] += 1
    else:                               # mitochondrial: strictly maternal
        out[dam] += 1
    return dict(out)


def _parent_alleles(locus: Locus, genotypes: Mapping[str, str], sex: str, who: str) -> Alleles:
    irrelevant = (locus.inheritance is Inheritance.MITOCHONDRIAL and sex == MALE) or (
        locus.inheritance is Inheritance.Y_LINKED and sex == FEMALE)
    if irrelevant:
        return ()
    if locus.symbol not in genotypes:
        raise GenotypeError(f"{locus.symbol}: {who} genotype missing")
    alleles = parse(genotypes[locus.symbol], locus, sex)
    if UNKNOWN in alleles:
        raise GenotypeError(f"{locus.symbol}: {who} is {fmt(alleles)}; resolve '?' before predicting")
    return alleles


@dataclass(frozen=True)
class Outcome:
    sex: str
    genotypes: tuple[tuple[str, str], ...]   # ((locus symbol, genotype), ...)
    probability: Fraction                    # joint probability, sex included

    def genotype(self, symbol: str) -> str:
        return dict(self.genotypes)[symbol]

    @property
    def label(self) -> str:
        return f"{self.sex}  " + "; ".join(f"{s} {g}" for s, g in self.genotypes)


def _matcher(want: Want) -> Callable[[str], bool]:
    if callable(want):
        return want
    wanted = {normalize(want)} if isinstance(want, str) else {normalize(w) for w in want}
    return lambda genotype: genotype in wanted


@dataclass
class CrossResult:
    loci: list[Locus]
    outcomes: list[Outcome]
    warnings: list[str] = field(default_factory=list)

    @property
    def symbols(self) -> list[str]:
        return [locus.symbol for locus in self.loci]

    def probability(self, wanted: Mapping[str, Want] | None = None, sex: str | None = None) -> Fraction:
        """P(an offspring matches every wanted genotype [and is of `sex`]).

        Values may be a genotype string, a collection of acceptable genotypes,
        or a predicate, e.g. {"Dele1": "fl/fl", "Cre": lambda g: "Tg" in g}.
        """
        tests = {symbol: _matcher(w) for symbol, w in (wanted or {}).items()}
        missing = set(tests) - set(self.symbols)
        if missing:
            raise KeyError(f"not part of this cross: {sorted(missing)}")
        return sum(
            (o.probability for o in self.outcomes
             if (sex is None or o.sex == sex) and all(t(o.genotype(s)) for s, t in tests.items())),
            Fraction(0),
        )

    def marginal(self, symbol: str, sex: str | None = None) -> dict[str, Fraction]:
        """Genotype distribution at one locus, conditional on sex if given."""
        dist: dict[str, Fraction] = defaultdict(Fraction)
        for o in self.outcomes:
            if sex is None or o.sex == sex:
                dist[o.genotype(symbol)] += o.probability
        total = sum(dist.values(), Fraction(0))
        return {g: p / total for g, p in sorted(dist.items(), key=lambda kv: (-kv[1], kv[0]))}

    def determined(self, symbol: str, sex: str) -> str | None:
        """The genotype every offspring of this sex must have, else None.

        Lets the colony fill in genotypes without PCR (fl/fl x fl/fl -> fl/fl).
        """
        if symbol not in self.symbols:
            return None
        dist = self.marginal(symbol, sex)
        return next(iter(dist)) if len(dist) == 1 else None

    def table(self) -> list[dict]:
        """JSON-friendly outcome table for APIs and UIs."""
        return [{"sex": o.sex, "genotypes": dict(o.genotypes), "probability": str(o.probability),
                 "percent": round(float(o.probability) * 100, 2)} for o in self.outcomes]


def cross(loci: Iterable[Locus], sire: Mapping[str, str], dam: Mapping[str, str]) -> CrossResult:
    """Expected offspring of sire x dam across loci.

    Assumes independent assortment; CrossResult.warnings lists loci that share
    a chromosome, where that assumption fails.
    """
    loci = list(loci)
    if len({locus.symbol for locus in loci}) != len(loci):
        raise ValueError("duplicate locus symbols")
    s = {locus.symbol: _parent_alleles(locus, sire, MALE, "sire") for locus in loci}
    d = {locus.symbol: _parent_alleles(locus, dam, FEMALE, "dam") for locus in loci}
    outcomes: list[Outcome] = []
    for sex in (MALE, FEMALE):
        per_locus = [_transmit(locus, s[locus.symbol], d[locus.symbol], sex).items() for locus in loci]
        for combo in product(*per_locus):
            p = Fraction(1, 2)
            for _, q in combo:
                p *= q
            genotypes = tuple((locus.symbol, fmt(alleles)) for locus, (alleles, _) in zip(loci, combo))
            outcomes.append(Outcome(sex, genotypes, p))
    outcomes.sort(key=lambda o: (-o.probability, o.sex, o.genotypes))
    return CrossResult(loci, outcomes, linkage_warnings(loci))


# ── consistency and linkage ─────────────────────────────────────────────────

def check_parentage(locus: Locus, child: str, child_sex: str,
                    sire: str | None = None, dam: str | None = None) -> bool | None:
    """Could `child` be produced by these parents at this locus?

    True  -> compatible (or not excluded, when one parent is untyped)
    False -> Mendelian exclusion: mislabeled sample or tag, wrong parent, or assay error
    None  -> nothing to compare (no relevant parental genotype)
    '?' alleles match anything.
    """
    c = parse(child, locus, child_sex)
    s = parse(sire, locus, MALE) if sire else None
    d = parse(dam, locus, FEMALE) if dam else None

    def ok(allele: str, pool: Alleles | None) -> bool:
        return pool is None or allele == UNKNOWN or UNKNOWN in pool or allele in pool

    inh = locus.inheritance
    if not c:                                      # daughter at a Y-linked locus
        return None
    if inh is Inheritance.MITOCHONDRIAL:
        return None if d is None else ok(c[0], d)
    if inh is Inheritance.Y_LINKED:
        return None if s is None else ok(c[0], s)
    if s is None and d is None:
        return None
    if inh is Inheritance.X_LINKED:
        if c[-1] == Y:                             # son: his X comes from the dam
            return None if d is None else ok(c[0], d)
        s = None if s is None else (s[0],)        # daughter: the sire passes his X
    return any(ok(x, s) and ok(y, d) for x, y in ((c[0], c[1]), (c[1], c[0])))


def haldane_r(distance_cm: float) -> float:
    """Recombination fraction from map distance (Haldane map function)."""
    return 0.5 * (1 - math.exp(-2 * abs(distance_cm) / 100))


def linkage_warnings(loci: Iterable[Locus]) -> list[str]:
    """Loci on one chromosome don't assort independently; the engine assumes they do."""
    by_chromosome: dict[str, list[Locus]] = defaultdict(list)
    for locus in loci:
        if locus.chromosome and locus.inheritance in (Inheritance.AUTOSOMAL, Inheritance.X_LINKED):
            by_chromosome[locus.chromosome.strip().upper().removeprefix("CHR")].append(locus)
    messages = []
    for chromosome, group in by_chromosome.items():
        for a, b in combinations(group, 2):
            if a.position_cm is not None and b.position_cm is not None:
                gap = abs(a.position_cm - b.position_cm)
                detail = f"~{gap:.0f} cM apart, recombination ~{haldane_r(gap):.0%}"
            else:
                detail = "map positions unknown"
            messages.append(f"{a.symbol} and {b.symbol} are both on chr {chromosome} ({detail}); "
                            "these predictions assume independent assortment and ignore cis/trans phase.")
    return messages


# ── breeding planning ───────────────────────────────────────────────────────

def poisson_sf(k: int, lam: float) -> float:
    """P(X >= k) for X ~ Poisson(lam)."""
    if k <= 0:
        return 1.0
    if lam <= 0:
        return 0.0
    cdf = sum(math.exp(-lam + i * math.log(lam) - math.lgamma(i + 1)) for i in range(k))
    return max(0.0, 1.0 - cdf)


def litters_needed(p_target: float, animals_needed: int, weaned_per_litter: float,
                   confidence: float = 0.9, max_litters: int = 1000) -> int:
    """Fewest litters that yield `animals_needed` target pups with the given confidence.

    Pups per litter ~ Poisson(weaned_per_litter) and each pup is a target with
    probability p_target (fold sex in with CrossResult.probability(..., sex=...)),
    so target pups over k litters ~ Poisson(k * weaned_per_litter * p_target).
    Mouse litter sizes vary less than a Poisson, so this errs toward a little extra breeding.
    """
    if not 0 < p_target <= 1:
        raise ValueError("p_target must be in (0, 1]")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be in (0, 1)")
    if animals_needed <= 0:
        return 0
    rate = weaned_per_litter * float(p_target)
    for k in range(1, max_litters + 1):
        if poisson_sf(animals_needed, k * rate) >= confidence:
            return k
    raise ValueError("target not reachable within max_litters; check the inputs")


def breeding_cages_needed(litters: int, days_available: int, first_litter_after_days: int = 24,
                          interlitter_days: int = 24, dams_per_cage: int = 1) -> int:
    """Breeding cages to set up now so `litters` are born within `days_available`.

    days_available runs from pairing to the latest acceptable birth date. The defaults
    assume ~19-21 d gestation plus a few days to mate, then continuous breeding through
    postpartum estrus; replace them with your strain's track record.
    """
    if litters <= 0:
        return 0
    if days_available < first_litter_after_days:
        raise ValueError("not enough time for a first litter")
    per_cage = (1 + (days_available - first_litter_after_days) // interlitter_days) * dams_per_cage
    return math.ceil(litters / per_cage)

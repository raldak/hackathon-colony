"""
What changes between species, in one place.

A workspace is for one species. Almost nothing in this app is mouse-specific — cages, animals,
matings, litters, studies, dosing, samples and freezer storage are the same shape for a rat — so
the species is a small table of differences rather than a parallel codebase:

  * husbandry defaults (gestation, weaning age, breeding ages) that feed ColonyPolicy
  * which outside sources can answer a question at all (MGI and IMPC are mouse-only)
  * what a person should be sent to instead when they cannot

Adding a species means adding a row here, not forking a screen. Species whose husbandry is a
different shape entirely — flies live in vials as populations, not as individuals with parents and
ear tags — are deliberately not in this table: they need their own colony model, and pretending
otherwise would produce a mouse-shaped screen that quietly lies.

Husbandry defaults below are ordinary published values for laboratory animals and a starting
point, not anybody's protocol: a lab overrides them in `Lab.config["policy"]`, and the IACUC
protocol is what actually governs.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Species:
    key: str
    name: str                       # "Mouse"
    plural: str                     # "mice"
    latin: str
    # Workspace accent, so you can see which one you are in. Keep these apart from each other
    # *and* from the signed-out site's green, or signing in does not look like going anywhere.
    # Each needs at least 4.5:1 against white, since white text sits on it in the nav.
    colour: str
    policy: dict = field(default_factory=dict)      # ColonyPolicy overrides
    # Which assistants have a source that can answer for this species.
    line_explorer: bool = False     # MGI recombinase report: mouse only
    repositories: bool = False      # IMPC products and MGI stock numbers: mouse only
    gene_source: str = ""           # readable name of where gene identity comes from
    links: tuple = ()               # (label, what, url template taking {query})

    def as_dict(self) -> dict:
        return {"key": self.key, "name": self.name, "plural": self.plural, "latin": self.latin,
                "colour": self.colour, "line_explorer": self.line_explorer,
                "repositories": self.repositories, "gene_source": self.gene_source}


MOUSE = Species(
    key="mouse", name="Mouse", plural="mice", latin="Mus musculus", colour="#3f4e9c",
    policy={},                      # ColonyPolicy's own defaults are the mouse ones
    line_explorer=True, repositories=True, gene_source="MGI",
    links=(("MGI", "nomenclature, alleles and phenotypes",
            "https://www.informatics.jax.org/quicksearch/summary?query={query}"),
           ("IMSR", "every repository holding a mouse line, worldwide",
            "https://www.findmice.org/summary?query={query}")),
)

RAT = Species(
    key="rat", name="Rat", plural="rats", latin="Rattus norvegicus", colour="#8a4a2b",
    policy={"gestation_days": 22, "wean_age_days": 21, "wean_latest_age_days": 28,
            "min_breeding_age_days": 70, "female_retire_age_days": 300, "male_retire_age_days": 420,
            "max_adults_per_cage": 2, "weaned_per_litter": 9.0},
    line_explorer=False,            # MGI's recombinase report is mouse-only; no rat equivalent found
    repositories=False,             # IMPC products and MGI stock numbers are mouse-only
    gene_source="RGD",
    links=(("RGD", "rat genes, strains and phenotypes",
            "https://rgd.mcw.edu/rgdweb/search/search.html?term={query}"),
           ("RRRC", "the Rat Resource and Research Center's strain catalogue",
            "https://www.rrrc.us/Strain/SearchResults.aspx?searchtext={query}"),
           ("Alliance of Genome Resources", "the same gene across species",
            "https://www.alliancegenome.org/search?q={query}")),
)

ALL = (MOUSE, RAT)
BY_KEY = {s.key: s for s in ALL}
DEFAULT = MOUSE
CHOICES = [(s.key, s.name) for s in ALL]


def get(key: str | None) -> Species:
    """Unknown or unset falls back to mouse, which is what every existing workspace is."""
    return BY_KEY.get((key or "").strip().lower(), DEFAULT)

"""
ChEMBL: the drug's development status, and a second citable identifier.

Source: the ChEMBL REST API at EMBL-EBI. ChEMBL data are CC BY-SA 3.0 — attribute ChEMBL wherever
these fields are shown, and see SOURCES.md before redistributing anything derived from them.

What this adds over PubChem is clinical context: how far the compound got (`max_phase`), whether
it was withdrawn, whether it carries a boxed warning, and which routes it is given by. None of
that is a dose, but it tells a person how much published mouse work is likely to exist.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from .http import SourceError, fetch

SEARCH_URL = "https://www.ebi.ac.uk/chembl/api/data/molecule/search"
MOLECULE_URL = "https://www.ebi.ac.uk/chembl/web_components/explore/compound/{chembl_id}"
PHASES = {"0.0": "preclinical", "0.5": "early phase 1", "1.0": "phase 1", "2.0": "phase 2",
          "3.0": "phase 3", "4.0": "approved"}


@dataclass
class Molecule:
    chembl_id: str
    name: str = ""
    phase: str = ""                 # readable: preclinical ... approved
    first_approval: int | None = None
    withdrawn: bool = False
    black_box_warning: bool = False
    molecule_type: str = ""
    routes: list[str] = field(default_factory=list)     # oral / parenteral / topical, as ChEMBL flags them
    formula: str = ""
    weight: str = ""
    url: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _phase(value) -> str:
    if value in (None, ""):
        return ""
    return PHASES.get(str(value), str(value))


def parse_search(payload: bytes | str) -> list[Molecule]:
    try:
        rows = json.loads(payload)["molecules"]
    except (ValueError, KeyError, TypeError) as error:
        raise SourceError("ChEMBL sent a reply this app couldn't read") from error
    molecules = []
    for row in rows:
        properties = row.get("molecule_properties") or {}
        molecules.append(Molecule(
            chembl_id=str(row.get("molecule_chembl_id", "")),
            name=str(row.get("pref_name") or "").title(),
            phase=_phase(row.get("max_phase")),
            first_approval=row.get("first_approval"),
            withdrawn=bool(row.get("withdrawn_flag")),
            black_box_warning=bool(row.get("black_box_warning")),
            molecule_type=str(row.get("molecule_type") or ""),
            routes=[name for name in ("oral", "parenteral", "topical") if row.get(name)],
            formula=str(properties.get("full_molformula") or ""),
            weight=str(properties.get("full_mwt") or ""),
            url=MOLECULE_URL.format(chembl_id=row.get("molecule_chembl_id", ""))))
    return [m for m in molecules if m.chembl_id]


def search(name: str, *, limit: int = 3) -> list[Molecule]:
    """Molecules matching a name. Nothing found is a normal answer, not an error."""
    name = " ".join((name or "").split())
    if not name:
        return []
    data = fetch(SEARCH_URL, {"q": name, "format": "json", "limit": limit},
                 cache_seconds=7 * 24 * 3600)
    return parse_search(data)


def lookup(name: str) -> Molecule | None:
    found = search(name, limit=1)
    return found[0] if found else None

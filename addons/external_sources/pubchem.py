"""
PubChem: turn a compound name into one identified compound, so every later number has something
to hang on.

Source: PubChem PUG REST. A CID is the citable identifier the PK assistant must attach to any
identity claim; without one, "compound X" in a dose table is just a word.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from urllib.parse import quote

from .http import SourceError, fetch

BASE = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound"
PROPERTIES = "MolecularFormula,MolecularWeight,InChIKey,IUPACName,CanonicalSMILES"
COMPOUND_URL = "https://pubchem.ncbi.nlm.nih.gov/compound/{cid}"
MAX_SYNONYMS = 12


@dataclass
class Compound:
    cid: int
    name: str                       # the name as asked for
    formula: str = ""
    weight: str = ""                # g/mol, as PubChem writes it
    inchikey: str = ""
    iupac_name: str = ""
    smiles: str = ""
    synonyms: list[str] = field(default_factory=list)
    url: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def parse_properties(payload: bytes | str, name: str) -> Compound:
    try:
        row = json.loads(payload)["PropertyTable"]["Properties"][0]
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise SourceError("PubChem sent a reply this app couldn't read") from error
    cid = int(row.get("CID", 0))
    if not cid:
        raise SourceError(f"PubChem has no compound called {name!r}")
    return Compound(
        cid=cid, name=name, formula=str(row.get("MolecularFormula", "")),
        weight=str(row.get("MolecularWeight", "")), inchikey=str(row.get("InChIKey", "")),
        iupac_name=str(row.get("IUPACName", "")),
        # PubChem renamed this field; accept either spelling rather than silently losing it.
        smiles=str(row.get("CanonicalSMILES") or row.get("ConnectivitySMILES") or ""),
        url=COMPOUND_URL.format(cid=cid))


def parse_synonyms(payload: bytes | str) -> list[str]:
    try:
        names = json.loads(payload)["InformationList"]["Information"][0]["Synonym"]
    except (ValueError, KeyError, IndexError, TypeError):
        return []
    return [str(n) for n in names[:MAX_SYNONYMS]]


def lookup(name: str, *, with_synonyms: bool = True) -> Compound:
    """One compound by name. A name PubChem doesn't know is an error, not an empty answer."""
    name = " ".join((name or "").split())
    if not name:
        raise SourceError("give a compound name to look up")
    data = fetch(f"{BASE}/name/{quote(name)}/property/{PROPERTIES}/JSON", cache_seconds=7 * 24 * 3600)
    compound = parse_properties(data, name)
    if with_synonyms:
        try:
            compound.synonyms = parse_synonyms(
                fetch(f"{BASE}/cid/{compound.cid}/synonyms/JSON", cache_seconds=7 * 24 * 3600))
        except SourceError:
            pass        # synonyms are a convenience; the identity is already established
    return compound

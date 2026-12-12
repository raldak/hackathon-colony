"""
Read-only tools the PK assistant may call. Public sources only.

There is no dose database here on purpose. Doses come from papers the model has to find and cite,
not from a table this app asserts.
"""

from __future__ import annotations

from addons.assistant_core.loop import Tool, ToolOutput
from addons.external_sources import chembl, europepmc, pubchem
from addons.external_sources.http import SourceError

MAX_TOOL_QUERY = 200


def _text(args: dict, key: str) -> str:
    value = " ".join(str(args.get(key, "")).split())
    if not value:
        raise SourceError(f"{key} is empty")
    if len(value) > MAX_TOOL_QUERY:
        raise SourceError(f"{key} is longer than {MAX_TOOL_QUERY} characters")
    return value


def _compound(args: dict) -> ToolOutput:
    compound = pubchem.lookup(_text(args, "name"))
    return ToolOutput(content=compound.as_dict(),
                      records={f"CID:{compound.cid}": {"kind": "compound", **compound.as_dict()}})


def _status(args: dict) -> ToolOutput:
    molecules = chembl.search(_text(args, "name"), limit=3)
    content = [m.as_dict() for m in molecules] or {"result": "ChEMBL has no molecule under this name"}
    return ToolOutput(content=content,
                      records={m.chembl_id: {"kind": "chembl", **m.as_dict()} for m in molecules})


def _papers(args: dict) -> ToolOutput:
    sort = args.get("sort") if args.get("sort") in ("relevance", "cited") else "relevance"
    papers = europepmc.search(_text(args, "query"), limit=8, sort=sort)
    content = [{"pmid": p.pmid, "title": p.title, "authors": p.authors, "journal": p.journal,
                "year": p.year, "cited_by": p.cited_by, "abstract": p.abstract} for p in papers]
    if not content:
        content = {"result": "no PubMed-indexed papers match this query"}
    return ToolOutput(content=content,
                      records={f"PMID:{p.pmid}": {"kind": "paper", **p.as_dict()} for p in papers})


COMPOUND_DESCRIPTION = (
    "Identify a compound in PubChem by name. Returns its CID, molecular formula, molecular weight, "
    "InChIKey, IUPAC name and synonyms. Do this first: the CID is the identifier every identity "
    "claim must cite, and the synonyms are what you should search the literature under, because "
    "papers often use a research code or salt form rather than the name a person typed.")

STATUS_DESCRIPTION = (
    "Look a compound up in ChEMBL for its development status: ChEMBL ID, highest phase reached, "
    "first approval year, whether it was withdrawn, whether it carries a boxed warning, and which "
    "routes it is given by. This is context, never a dose. An approved drug usually has far more "
    "published mouse pharmacokinetics than a tool compound.")

LITERATURE_DESCRIPTION = (
    "Search PubMed-indexed papers through Europe PMC. Returns PMID, title, authors, journal, year, "
    "citation count and abstract; abstracts are truncated. Supports quoted phrases and AND/OR. "
    "This is where doses and PK parameters come from. Combine a compound synonym with terms such as "
    "pharmacokinetics, plasma concentration, half-life, bioavailability, intraperitoneal, oral "
    "gavage, mouse, C57BL/6. Use sort='cited' for the foundational studies.")

TOOLS = [
    Tool(name="identify_compound", description=COMPOUND_DESCRIPTION,
         input_schema={"type": "object", "properties": {
             "name": {"type": "string", "description": "Compound name, e.g. metformin"}},
             "required": ["name"]},
         run=_compound),
    Tool(name="development_status", description=STATUS_DESCRIPTION,
         input_schema={"type": "object", "properties": {
             "name": {"type": "string", "description": "Compound name"}},
             "required": ["name"]},
         run=_status),
    Tool(name="search_literature", description=LITERATURE_DESCRIPTION,
         input_schema={"type": "object", "properties": {
             "query": {"type": "string",
                       "description": 'e.g. metformin AND pharmacokinetics AND mouse'},
             "sort": {"type": "string", "enum": ["relevance", "cited"]}},
             "required": ["query"]},
         run=_papers),
]

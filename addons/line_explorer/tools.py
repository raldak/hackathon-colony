"""Read-only tools the Line Explorer may call. Public sources only."""

from __future__ import annotations

from addons.assistant_core.loop import Tool, ToolOutput
from addons.external_sources import europepmc, mgi, stocks
from addons.external_sources.http import SourceError

MAX_TOOL_QUERY = 200


def _query(args: dict) -> str:
    query = " ".join(str(args.get("query", "")).split())
    if not query:
        raise SourceError("query is empty")
    if len(query) > MAX_TOOL_QUERY:
        raise SourceError(f"query is longer than {MAX_TOOL_QUERY} characters")
    return query


def _mgi(args: dict) -> ToolOutput:
    alleles = mgi.search_recombinase(_query(args), limit=10)
    held = _stock_numbers(alleles)
    content = [{"mgi_id": a.mgi_id, "symbol": a.symbol, "name": a.name, "driver": a.driver,
                "activity_detected_in": a.detected_in, "activity_absent_in": a.absent_in,
                "imsr_repository_lines": a.imsr_strains[:8],
                "repository_stock_numbers": [s["full_id"] for s in held.get(a.mgi_id, [])]}
               for a in alleles]
    if not content:
        content = {"result": "no recombinase alleles in MGI match this query"}
    return ToolOutput(content=content,
                      records={a.mgi_id: {"kind": "mgi", "stocks": held.get(a.mgi_id, []),
                                          **a.as_dict()} for a in alleles})


def _stock_numbers(alleles) -> dict[str, list[dict]]:
    """Stock numbers per allele, when MGI's report has them. A failure here loses the numbers,
    never the answer: the line's activity is the question, the stock number is a convenience."""
    try:
        index = stocks._index()
    except SourceError:
        return {}
    return {a.mgi_id: [s.as_dict() for s in stocks.for_allele(a.mgi_id, index=index)]
            for a in alleles}


def _papers(args: dict) -> ToolOutput:
    sort = args.get("sort") if args.get("sort") in ("relevance", "cited") else "relevance"
    papers = europepmc.search(_query(args), limit=8, sort=sort)
    content = [{"pmid": p.pmid, "title": p.title, "authors": p.authors, "journal": p.journal,
                "year": p.year, "cited_by": p.cited_by, "abstract": p.abstract} for p in papers]
    if not content:
        content = {"result": "no PubMed-indexed papers match this query"}
    return ToolOutput(content=content,
                      records={f"PMID:{p.pmid}": {"kind": "paper", **p.as_dict()} for p in papers})


MGI_DESCRIPTION = (
    "Look up recombinase (Cre, Dre, Flp) alleles in MGI's curated recombinase activity report. "
    "Accepts a driver gene symbol (Vil1, Myh6, Alb), a driver with suffix (Vil1-cre), an allele "
    "symbol, or an MGI ID. Returns each allele's MGI ID, the anatomical systems where MGI curators "
    "recorded activity as detected or as absent, and repository lines held in IMSR. "
    "Use official MGI gene symbols: 'Vil1' not 'Villin', 'Myh6' not 'alpha-MHC'.")

LITERATURE_DESCRIPTION = (
    "Search PubMed-indexed papers through Europe PMC. Returns PMID, title, authors, journal, year, "
    "citation count and abstract; abstracts are truncated. Supports quoted phrases and AND/OR. "
    "Use sort='cited' to find the original characterization papers, 'relevance' for specific "
    "questions such as ectopic or germline activity. Search several times from different angles.")

TOOLS = [
    Tool(name="mgi_recombinase", description=MGI_DESCRIPTION,
         input_schema={"type": "object", "properties": {
             "query": {"type": "string", "description": "Gene symbol, allele symbol or MGI ID"}},
             "required": ["query"]},
         run=_mgi),
    Tool(name="search_literature", description=LITERATURE_DESCRIPTION,
         input_schema={"type": "object", "properties": {
             "query": {"type": "string", "description": 'e.g. "Vil1-cre" AND (ectopic OR germline)'},
             "sort": {"type": "string", "enum": ["relevance", "cited"]}},
             "required": ["query"]},
         run=_papers),
]

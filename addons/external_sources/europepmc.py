"""
Literature search through the Europe PMC REST API (includes all of PubMed, with PMIDs).

https://www.ebi.ac.uk/europepmc/webservices/rest/search : free, no key. EMBL-EBI terms: don't
overload the service (paced and cached here) and credit the source. Abstracts stay the
publishers'; the app shows short excerpts with a link to the paper.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from .http import SourceError, fetch

SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
MAX_QUERY = 300


@dataclass
class Paper:
    pmid: str
    title: str
    authors: str
    journal: str
    year: str
    doi: str
    abstract: str
    cited_by: int
    url: str

    def as_dict(self) -> dict:
        return asdict(self)


def parse_results(data: bytes) -> list[Paper]:
    try:
        payload = json.loads(data)
        results = payload["resultList"]["result"]
    except (ValueError, KeyError, TypeError):
        raise SourceError("Europe PMC sent a response the app couldn't read") from None
    papers = []
    for r in results:
        pmid = str(r.get("pmid") or "")
        if not pmid:          # keep to PubMed records, so every paper has a PMID to cite
            continue
        papers.append(Paper(
            pmid=pmid, title=(r.get("title") or "").strip(), authors=r.get("authorString") or "",
            journal=((r.get("journalInfo") or {}).get("journal") or {}).get("title", ""),
            year=str(r.get("pubYear") or ""), doi=r.get("doi") or "",
            abstract=(r.get("abstractText") or "").replace("<h4>", " ").replace("</h4>", " ")[:1500],
            cited_by=int(r.get("citedByCount") or 0), url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"))
    return papers


def search(query: str, *, limit: int = 8, sort: str = "relevance") -> list[Paper]:
    """Papers matching a Europe PMC query (supports quotes, AND/OR). sort: 'relevance' or 'cited'."""
    query = " ".join(query.split())
    if not query:
        return []
    if len(query) > MAX_QUERY:
        raise SourceError(f"the search is longer than {MAX_QUERY} characters")
    params = {"query": f"({query}) AND SRC:MED", "format": "json", "resultType": "core",
              "pageSize": max(1, min(limit, 25))}
    if sort == "cited":
        params["sort"] = "CITED desc"
    return parse_results(fetch(SEARCH_URL, params, cache_seconds=24 * 3600))

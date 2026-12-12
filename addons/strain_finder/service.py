"""
Find a line: who sells it, whether this lab already has it, and where to look next.

Four answers, kept apart on purpose:

  * `repositories` — IMPC products, each with the repository that distributes it and a link to
    order. Empty means IMPC never made this line, not that no one has it.
  * `in_colony` — strains and loci already in *this lab's* records whose names mention the query.
    This is the cheap answer nobody checks: the line is often already down the corridor.
  * `stocks` — repository stock numbers (JAX:005287 and the like) for the gene, from MGI's
    published report. JAX itself is never read: its site terms restrict reuse and it publishes no
    API, so the licensed route to the same number is MGI's own CC BY 4.0 report (SOURCES.md).
  * `elsewhere` — searches a person should open themselves. IMSR has no API and its terms don't
    address automated access (SOURCES.md), so this app links out and never queries it.

Only the query string leaves the app. Colony records are matched here, locally.
"""

from __future__ import annotations

import re
from urllib.parse import quote

from django.db.models import Q

from addons.external_sources import impc, mgi, stocks
from addons.external_sources.http import SourceError
from colony.models import Locus, Strain

MAX_QUERY = 120
CRE_HINT = re.compile(r"(cre|flp|dre)", re.IGNORECASE)


class QueryRejected(Exception):
    """The question wasn't usable. The message is safe to show."""


def clean_query(raw: str) -> str:
    query = " ".join((raw or "").split())
    if not query:
        raise QueryRejected("type a gene, allele or line name to look for")
    if len(query) > MAX_QUERY:
        raise QueryRejected(f"keep it under {MAX_QUERY} characters — a gene or line name, not a sentence")
    return query


def _gene_symbol(query: str) -> str:
    """IMPC indexes by marker symbol, so Vil1-cre has to become Vil1 before asking."""
    first = query.split()[0]
    return mgi.CRE_SUFFIX.sub("", first) or first


def in_colony(lab, query: str) -> dict:
    """Strains and loci this lab already records whose name or symbol mentions the query."""
    strains = Strain.objects.filter(lab=lab).filter(
        Q(name__icontains=query) | Q(common_name__icontains=query) | Q(source_id__icontains=query)
    ).order_by("name")[:20]
    loci = Locus.objects.filter(lab=lab).filter(
        Q(symbol__icontains=query) | Q(label__icontains=query)).order_by("symbol")[:20]
    return {
        "strains": [{"id": s.id, "name": s.name, "common_name": s.common_name,
                     "background": s.background, "source_id": s.source_id,
                     "mice": s.mice.filter(status="alive").count()} for s in strains],
        "loci": [{"id": loc.id, "symbol": loc.symbol, "label": loc.label} for loc in loci],
    }


def elsewhere(query: str, symbol: str) -> list[dict]:
    """Searches for a person to open. We link; we don't scrape these."""
    return [
        {"name": "IMSR", "what": "every repository holding a mouse line, worldwide",
         "url": f"https://www.findmice.org/summary?query={quote(query)}"},
        {"name": "MGI", "what": "official nomenclature, alleles and phenotypes",
         "url": f"https://www.informatics.jax.org/quicksearch/summary?query={quote(query)}"},
        {"name": "IMPC", "what": f"phenotype data for {symbol}",
         "url": impc.IMPC_GENE_URL.format(symbol=quote(symbol))},
    ]


def find(lab, raw_query: str) -> dict:
    """One search. An outside source being down degrades the answer; it doesn't lose the rest."""
    query = clean_query(raw_query)
    symbol = _gene_symbol(query)
    result = {
        "query": query, "gene_symbol": symbol,
        "repositories": [], "stocks": [], "drivers": [], "in_colony": in_colony(lab, query),
        "elsewhere": elsewhere(query, symbol), "problems": [],
    }
    try:
        found = impc.search(symbol)
        result["repositories"] = [p.as_dict() for p in found.products]
    except SourceError as error:
        result["problems"].append(f"IMPC: {error}")
    try:
        result["stocks"] = [s.as_dict() for s in stocks.for_gene(symbol)]
    except SourceError as error:
        result["problems"].append(f"MGI stock numbers: {error}")
    if CRE_HINT.search(query):
        try:
            result["drivers"] = [a.as_dict() for a in mgi.search_recombinase(query)[:10]]
        except SourceError as error:
            result["problems"].append(f"MGI: {error}")
    return result

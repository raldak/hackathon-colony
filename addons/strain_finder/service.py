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

from addons.external_sources import impc, mgi, rgd, stocks
from addons.external_sources.http import SourceError
from colony.models import Locus, Strain

MAX_QUERY = 120
MOUSE_ONLY = "mice only"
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


def elsewhere(species, query: str, symbol: str) -> list[dict]:
    """Searches for a person to open. We link; we don't scrape these."""
    links = [{"name": name, "what": what, "url": url.format(query=quote(query))}
             for name, what, url in species.links]
    if species.repositories:
        links.append({"name": "IMPC", "what": f"phenotype data for {symbol}",
                      "url": impc.IMPC_GENE_URL.format(symbol=quote(symbol))})
    return links


def find(lab, raw_query: str) -> dict:
    """One search, in this workspace's species.

    Sources that cannot answer for this species are left out and said so, rather than returning
    mouse results for a rat gene — which would look like an answer and be wrong.
    """
    species = lab.species_info
    query = clean_query(raw_query)
    symbol = _gene_symbol(query)
    result = {
        "query": query, "gene_symbol": symbol,
        "species": species.as_dict(),
        "gene": None, "repositories": [], "stocks": [], "drivers": [],
        "in_colony": in_colony(lab, query),
        "elsewhere": elsewhere(species, query, symbol), "problems": [], "not_covered": [],
    }
    if species.repositories:
        try:
            found = impc.search(symbol)
            result["repositories"] = [p.as_dict() for p in found.products]
        except SourceError as error:
            result["problems"].append(f"IMPC: {error}")
        try:
            result["stocks"] = [s.as_dict() for s in stocks.for_gene(symbol)]
        except SourceError as error:
            result["problems"].append(f"MGI stock numbers: {error}")
    else:
        result["not_covered"].append(
            f"Repository products and stock numbers come from the IMPC and MGI, which cover "
            f"{MOUSE_ONLY}. For {species.plural}, use the searches below.")
    if species.key == "rat":
        try:
            result["gene"] = rgd.lookup(symbol).as_dict()
        except SourceError as error:
            result["problems"].append(f"RGD: {error}")
    if species.line_explorer and CRE_HINT.search(query):
        try:
            result["drivers"] = [a.as_dict() for a in mgi.search_recombinase(query)[:10]]
        except SourceError as error:
            result["problems"].append(f"MGI: {error}")
    return result

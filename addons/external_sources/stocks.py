"""
Repository stock numbers: JAX:005287 rather than "a JAX line exists".

Source: MGI's public disease-model report, which carries a "Repository ID" column that MGI itself
sources from IMSR. That matters legally as well as practically. The Jackson Laboratory's own site
terms say its content may not be reused for public purposes without written permission, and
neither JAX nor IMSR publishes an API, so this app never reads either (SOURCES.md). MGI publishes
these same stock numbers under CC BY 4.0, so this is the licensed route to the same fact.

What it does not cover: the report is built from disease models, so an allele that has never been
annotated to a disease will not be in it. A miss here means "not in this report", never "no
repository holds it" — the IMSR link-out is still the complete answer.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from urllib.parse import quote

from django.core.cache import cache

from .http import SourceError, fetch

REPORT_URL = "https://www.informatics.jax.org/downloads/reports/MGI_DiseaseMouseModel.rpt"
IMSR_SEARCH_URL = "https://www.findmice.org/summary?query={query}"

# Only link shapes that were fetched and returned 200 are used. Every other repository goes to an
# IMSR search, which is a search this app is allowed to link to and a person can read.
LINKS = {
    "JAX": "https://www.jax.org/strain/{id}",
    "MMRRC": "https://www.mmrrc.org/catalog/sds.php?mmrrc_id={id}",
    "EM": "https://www.infrafrontier.eu/emma/strain-search/?keyword={full}",
}
NAMES = {
    "JAX": "The Jackson Laboratory", "MMRRC": "MMRRC", "EM": "EMMA / INFRAFRONTIER",
    "TAC": "Taconic", "RBRC": "RIKEN BRC", "CARD": "CARD, Kumamoto", "APB": "Australian Phenomics",
    "CMMR": "Canadian Mouse Mutant Repository", "TIGM": "Texas A&M Institute for Genomic Medicine",
    "ORNL": "Oak Ridge", "HAR": "MRC Harwell", "GPT": "GemPharmatech", "Cyagen": "Cyagen",
    "VCMR": "Veterinary Canadian Mouse Repository",
}
# Column numbers are 1-based as the report's own header describes them.
ALLELE_ID = 7 - 1
ALLELE_REPOSITORIES = 9 - 1
MARKER_SYMBOL = 11 - 1
GENE_REPOSITORIES = 13 - 1
MIN_COLUMNS = 13
_PREFIX = re.compile(r"^([A-Za-z]+):(.+)$")


@dataclass(frozen=True)
class Stock:
    repository: str         # short code as MGI writes it, e.g. JAX
    repository_name: str    # readable, e.g. The Jackson Laboratory
    stock_id: str           # e.g. 005287
    full_id: str            # e.g. JAX:005287 — the thing to cite and to search IMSR with
    url: str

    def as_dict(self) -> dict:
        return asdict(self)


def _stock(token: str) -> Stock | None:
    token = token.strip()
    if not token:
        return None
    match = _PREFIX.match(token)
    # Some repositories write the stock number with no prefix at all (RBRC02428). Keep it whole
    # rather than guess at a repository, and send it to IMSR.
    code, stock_id = (match.group(1), match.group(2)) if match else ("", token)
    template = LINKS.get(code)
    url = (template.format(id=quote(stock_id), full=quote(token)) if template
           else IMSR_SEARCH_URL.format(query=quote(token)))
    return Stock(repository=code or "other", repository_name=NAMES.get(code, code or "see IMSR"),
                 stock_id=stock_id, full_id=token, url=url)


def _stocks(cell: str) -> list[Stock]:
    found = []
    for token in (cell or "").split("|"):
        stock = _stock(token)
        if stock is not None and stock not in found:
            found.append(stock)
    return found


def parse_report(text: str) -> tuple[dict[str, list[Stock]], dict[str, list[Stock]]]:
    """Returns (stocks by allele MGI ID, stocks by marker symbol lowercased)."""
    by_allele: dict[str, list[Stock]] = {}
    by_marker: dict[str, list[Stock]] = {}
    rows = 0
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.split("\t")
        if len(cells) < MIN_COLUMNS:
            continue
        rows += 1
        allele = cells[ALLELE_ID].strip()
        if allele.startswith("MGI:"):
            for stock in _stocks(cells[ALLELE_REPOSITORIES]):
                held = by_allele.setdefault(allele, [])
                if stock not in held:
                    held.append(stock)
        marker = cells[MARKER_SYMBOL].strip().lower()
        if marker:
            for stock in _stocks(cells[GENE_REPOSITORIES]):
                held = by_marker.setdefault(marker, [])
                if stock not in held:
                    held.append(stock)
    if not rows:
        raise SourceError("MGI's disease-model report had no readable rows (its format may have changed)")
    return by_allele, by_marker


INDEX_KEY = "mgi-stocks:v1"
INDEX_SECONDS = 24 * 3600


def _index() -> tuple[dict[str, list[Stock]], dict[str, list[Stock]]]:
    """The parsed index, downloaded at most once a day.

    The report is ~14 MB, so the raw bytes are deliberately not kept (cache_seconds=0): the parsed
    index is far smaller and is the thing worth holding on to.
    """
    hit = cache.get(INDEX_KEY)
    if hit is not None:
        return hit
    data = fetch(REPORT_URL, cache_seconds=0)
    index = parse_report(data.decode("utf-8", errors="replace"))
    cache.set(INDEX_KEY, index, INDEX_SECONDS)
    return index


def for_allele(mgi_id: str, *, index=None) -> list[Stock]:
    """Repository stocks holding one allele. An empty list means 'not in this report'."""
    by_allele, _ = index if index is not None else _index()
    return by_allele.get((mgi_id or "").strip(), [])


def for_gene(symbol: str, *, index=None) -> list[Stock]:
    """Repository stocks holding any mutant allele of one gene."""
    _, by_marker = index if index is not None else _index()
    return by_marker.get((symbol or "").strip().lower(), [])


def imsr_url(query: str) -> str:
    return IMSR_SEARCH_URL.format(query=quote(query))

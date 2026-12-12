"""
RGD: rat gene identity, so a rat workspace has something solid to search the literature under.

Source: the Rat Genome Database REST API at the Medical College of Wisconsin. RGD data are CC BY
4.0 (https://rgd.mcw.edu/wg/citing-rgd/, checked 2026-12-11): cite RGD and the gene's RGD ID.

Scope is deliberately narrow. RGD's Swagger page is JavaScript-rendered and publishes no OpenAPI
document, so the rat strain endpoints could not be read and are not guessed at: a rat workspace
gets gene identity from here and is sent to RGD and the RRRC for strains. No rate limit is stated
anywhere this app could read, so requests are paced at one per second.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from urllib.parse import quote

from .http import SourceError, fetch

GENE_URL = "https://rest.rgd.mcw.edu/rgdws/genes/{symbol}/{species}"
REPORT_URL = "https://rgd.mcw.edu/rgdweb/report/gene/main.html?id={rgd_id}"
RAT = 3                             # RGD's species key for Rattus norvegicus


@dataclass
class Gene:
    rgd_id: int
    symbol: str
    name: str = ""
    description: str = ""
    gene_type: str = ""
    url: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def parse_gene(payload: bytes | str, symbol: str) -> Gene:
    try:
        row = json.loads(payload)
    except ValueError as error:
        raise SourceError("RGD sent a reply this app couldn't read") from error
    if isinstance(row, list):
        row = row[0] if row else {}
    rgd_id = row.get("rgdId")
    if not rgd_id:
        raise SourceError(f"RGD has no rat gene called {symbol!r}")
    return Gene(rgd_id=int(rgd_id), symbol=str(row.get("symbol") or symbol),
                name=str(row.get("name") or ""),
                description=str(row.get("description") or ""),
                gene_type=str(row.get("type") or ""),
                url=REPORT_URL.format(rgd_id=int(rgd_id)))


def lookup(symbol: str, *, species: int = RAT) -> Gene:
    symbol = " ".join((symbol or "").split())
    if not symbol:
        raise SourceError("give a gene symbol to look up")
    data = fetch(GENE_URL.format(symbol=quote(symbol), species=species),
                 cache_seconds=7 * 24 * 3600)
    return parse_gene(data, symbol)

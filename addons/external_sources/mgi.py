"""
MGI recombinase (Cre) alleles: where each driver is active, by anatomical system.

Source: MGI's public report MGI_Recombinase_Full.rpt (one official download, refreshed by MGI
weekly; cached here for a day). MGI data are CC BY 4.0: cite MGI and the allele's MGI ID.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from urllib.parse import quote

from .http import SourceError, fetch

REPORT_URL = "https://www.informatics.jax.org/downloads/reports/MGI_Recombinase_Full.rpt"
ALLELE_URL = "https://www.informatics.jax.org/allele/{mgi_id}"
IMSR_SEARCH_URL = "https://www.findmice.org/summary?query={query}"
CRE_SUFFIX = re.compile(r"[\s\-_]*(i?cre(/?ert2?|/esr1\*?|ert2?)?|flpo?|dre)\s*$", re.IGNORECASE)


@dataclass
class RecombinaseAllele:
    mgi_id: str
    symbol: str
    name: str
    driver: str
    detected_in: list[str] = field(default_factory=list)     # anatomical systems with activity detected
    absent_in: list[str] = field(default_factory=list)       # systems assayed with no activity
    imsr_strains: list[str] = field(default_factory=list)    # repository lines listed in IMSR
    url: str = ""
    imsr_url: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def parse_report(text: str) -> list[RecombinaseAllele]:
    alleles = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.split("\t")
        if len(cells) != 7 or not cells[6].startswith("MGI:"):
            continue
        driver, symbol, name, detected, absent, strains, mgi_id = (c.strip() for c in cells)
        alleles.append(RecombinaseAllele(
            mgi_id=mgi_id, symbol=symbol, name=name, driver=driver,
            detected_in=[s for s in detected.split("|") if s], absent_in=[s for s in absent.split("|") if s],
            imsr_strains=[s for s in strains.split("|") if s], url=ALLELE_URL.format(mgi_id=mgi_id),
            imsr_url=IMSR_SEARCH_URL.format(query=quote(symbol))))
    if not alleles:
        raise SourceError("MGI's recombinase report had no readable rows (its format may have changed)")
    return alleles


def _report() -> list[RecombinaseAllele]:
    data = fetch(REPORT_URL, cache_seconds=24 * 3600)
    return parse_report(data.decode("utf-8", errors="replace"))


def search_recombinase(query: str, *, limit: int = 25, alleles: list[RecombinaseAllele] | None = None
                       ) -> list[RecombinaseAllele]:
    """Alleles matching an MGI ID, an allele symbol, or a driver like 'Myh6-cre' or 'Myh6'."""
    query = query.strip()
    if not query:
        return []
    alleles = alleles if alleles is not None else _report()
    q = query.lower()
    driver = CRE_SUFFIX.sub("", query).strip().lower()
    scored = []
    for a in alleles:
        symbol = a.symbol.lower()
        if q == a.mgi_id.lower() or q == symbol:
            score = 0
        elif driver and a.driver.lower() == driver:
            score = 1
        elif q in symbol or (driver and len(driver) > 2 and f"({driver}-" in symbol):
            score = 2
        else:
            continue
        scored.append((score, not a.detected_in, not a.imsr_strains, a.symbol, a))
    scored.sort(key=lambda t: t[:4])
    return [t[-1] for t in scored[:limit]]

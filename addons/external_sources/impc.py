"""
IMPC products: which repository will sell you a line, as mice or as ES cells.

Source: the IMPC's public Solr index at EMBL-EBI, `product` core. It covers lines made by the
IMPC/KOMP/EUCOMM programmes only — a line made in somebody's own lab will not be in here, and an
empty result means "not in IMPC", never "does not exist". IMPC content is CC BY 4.0: cite the IMPC.

Every product row says what you would actually receive (live mice, frozen embryos through the
repository, or ES cells that still need injecting and rederiving), which matters more to a colony
than the allele name: ES-cell-only means months of work before the first mouse.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from .http import SourceError, fetch

SEARCH_URL = "https://www.ebi.ac.uk/mi/impc/solr/product/select"
IMPC_GENE_URL = "https://www.mousephenotype.org/data/search?term={symbol}"
MAX_ROWS = 100

KIND_LABELS = {"mouse": "live mice or frozen embryos", "es_cell": "ES cells (needs rederivation)"}


@dataclass
class Product:
    kind: str                       # mouse | es_cell
    kind_label: str
    allele_name: str                # e.g. tm1a(EUCOMM)Wtsi
    allele_description: str         # e.g. "KO first allele (reporter-tagged insertion ...)"
    marker_symbol: str
    mgi_id: str
    repository: str                 # EMMA, KOMP, MMRRC, EUMMCR, ...
    order_url: str
    production_centre: str = ""
    background: str = ""            # background colony strain, when the row states one
    status: str = ""                # e.g. "Genotype Confirmed"
    name: str = ""                  # the repository's own colony/clone name

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ProductSearch:
    symbol: str
    products: list[Product] = field(default_factory=list)
    impc_url: str = ""

    def as_dict(self) -> dict:
        return {"symbol": self.symbol, "impc_url": self.impc_url,
                "products": [p.as_dict() for p in self.products]}


def _first(doc: dict, key: str) -> str:
    """Solr returns most of these fields as single-item lists."""
    value = doc.get(key)
    if isinstance(value, list):
        return str(value[0]).strip() if value else ""
    return str(value).strip() if value else ""


def _background(doc: dict) -> str:
    for entry in doc.get("genetic_info", []):
        for part in str(entry).split("|"):
            label, _, value = part.partition(":")
            if label.strip() == "background_colony_strain" and value.strip():
                return value.strip()
    return ""


def parse_products(payload: bytes | str, symbol: str) -> ProductSearch:
    try:
        docs = json.loads(payload)["response"]["docs"]
    except (ValueError, KeyError, TypeError) as error:
        raise SourceError("IMPC sent a reply this app couldn't read") from error
    products = []
    for doc in docs:
        kind = str(doc.get("type", "")).strip()
        if kind not in KIND_LABELS:
            continue
        products.append(Product(
            kind=kind, kind_label=KIND_LABELS[kind],
            allele_name=str(doc.get("allele_name", "")).strip(),
            allele_description=str(doc.get("allele_description", "")).strip(),
            marker_symbol=str(doc.get("marker_symbol", "")).strip(),
            mgi_id=str(doc.get("mgi_accession_id", "")).strip(),
            repository=_first(doc, "order_names"), order_url=_first(doc, "order_links"),
            production_centre=str(doc.get("production_centre", "")).strip(),
            background=_background(doc), status=str(doc.get("status", "")).strip(),
            name=str(doc.get("name", "")).strip()))
    # Mice before ES cells: a line you can order as an animal beats one you would have to derive.
    products.sort(key=lambda p: (p.kind != "mouse", p.allele_name, p.repository))
    return ProductSearch(symbol=symbol, products=products,
                         impc_url=IMPC_GENE_URL.format(symbol=symbol))


def search(symbol: str) -> ProductSearch:
    """Orderable products for one gene symbol. No results is a normal answer, not an error."""
    symbol = symbol.strip()
    if not symbol:
        raise SourceError("give a gene symbol to look up")
    data = fetch(SEARCH_URL, {"q": f'marker_symbol:"{symbol}"', "fq": "type:(mouse OR es_cell)",
                              "rows": MAX_ROWS, "wt": "json"}, cache_seconds=24 * 3600)
    return parse_products(data, symbol)

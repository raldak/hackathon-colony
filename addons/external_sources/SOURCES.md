# Outside data sources

Only this add-on talks to outside sites (CLAUDE.md rule 10). Hosts are allow-listed in
`COLONY_EXTERNAL_HOSTS`; every request has a timeout, a generic User-Agent, per-host pacing,
retries with backoff, and a cache. Only public identifiers (gene, allele, strain, compound names)
are sent; never colony records.

| Source | What we use | Endpoint | Limits | Key | Terms (checked 2026-12-11) |
|---|---|---|---|---|---|
| MGI recombinase report | Cre/Flp/Dre alleles: driver, MGI ID, anatomical systems where activity was detected or absent, IMSR lines | `https://www.informatics.jax.org/downloads/reports/MGI_Recombinase_Full.rpt` (official public report, ~0.9 MB, regenerated weekly) | One download per day (cached 24 h); paced 1 request/s | None | MGI data and annotations are CC BY 4.0 (https://www.informatics.jax.org/mgihome/other/copyright.shtml): cite MGI and the MGI ID. Images may not be redistributed (not used). |
| Europe PMC | Literature search (PubMed records only, so every paper has a PMID); title, authors, journal, year, DOI, abstract excerpt, citation count | `https://www.ebi.ac.uk/europepmc/webservices/rest/search` | No published hard limit; paced 5 requests/s, cached 24 h | None | EMBL-EBI terms (https://www.ebi.ac.uk/about/terms-of-use): use only the provided interfaces, don't overload, attribute the source. Abstracts remain under the publishers' rights; we show short excerpts with a link. |
| IMPC products | Which repository sells a line and in what form (live mice / frozen embryos vs ES cells that still need rederiving): allele name and description, repository, order link, production centre, background strain, status | `https://www.ebi.ac.uk/mi/impc/solr/product/select` (public Solr index, `product` core) | No published hard limit; shares the 5 requests/s pace for `www.ebi.ac.uk`, cached 24 h | None | IMPC content is CC BY 4.0 (https://www.mousephenotype.org/, footer); EMBL-EBI terms as above. Covers IMPC/KOMP/EUCOMM lines only — an empty result means *not in IMPC*, never *does not exist*. |
| IMSR (findmice.org) | **Link-out only.** IMSR line names come from the MGI report above; the app builds a search link `https://www.findmice.org/summary?query=<allele>` for a person to open | none (no API or download offered) | not queried | — | https://www.findmice.org/copyright: research and educational use; commercial use needs JAX permission; automated access not addressed, so the app doesn't query it. Contact: imsr-admin@jax.org |
| PubMed (NCBI E-utilities) | Not used directly: Europe PMC covers PubMed with PMIDs. NCBI's documentation page blocked automated reading; its published policy is 3 requests/s without an API key, with `tool` and `email` parameters. Add a client only if Europe PMC proves insufficient. | — | — | optional | https://www.ncbi.nlm.nih.gov/books/NBK25497/ |

Recorded fixtures for tests are in `tests/fixtures/` (recorded 2026-12-11; abstracts trimmed).

"""Offline tests: every network call is replaced by a recorded response or a simulated failure."""

import urllib.error
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from addons.external_sources import chembl, europepmc, http, impc, mgi, pubchem, rgd, stocks

FIXTURES = Path(__file__).parent / "fixtures"


class OfflineTestCase(SimpleTestCase):
    def setUp(self):
        cache.clear()
        patches = [mock.patch.object(http, "_open", side_effect=AssertionError("tests must not call live sites")),
                   mock.patch.object(http.time, "sleep")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def serve(self, *responses):
        http._open.side_effect = list(responses)
        return http._open


class MgiTests(OfflineTestCase):
    def setUp(self):
        super().setUp()
        self.alleles = mgi.parse_report((FIXTURES / "mgi_recombinase_sample.rpt").read_text())

    def test_parses_systems_strains_and_links(self):
        a = next(x for x in self.alleles if x.mgi_id == "MGI:2386742")
        self.assertEqual(a.symbol, "Tg(Myh6-cre)2182Mds")
        self.assertIn("cardiovascular system", a.detected_in)
        self.assertIn("liver & biliary system", a.absent_in)
        self.assertIn("B6.FVB-Tg(Myh6-cre)2182Mds/J", a.imsr_strains)
        self.assertEqual(a.url, "https://www.informatics.jax.org/allele/MGI:2386742")
        self.assertTrue(a.imsr_url.startswith("https://www.findmice.org/summary?query=Tg%28Myh6-cre%29"))

    def test_search_by_driver_symbol_and_id(self):
        by_driver = mgi.search_recombinase("Myh6-cre", alleles=self.alleles)
        self.assertTrue(by_driver and all(a.driver == "Myh6" for a in by_driver))
        self.assertTrue(by_driver[0].detected_in)                      # characterized lines first
        self.assertEqual(mgi.search_recombinase("MGI:2386742", alleles=self.alleles)[0].symbol, "Tg(Myh6-cre)2182Mds")
        self.assertEqual(mgi.search_recombinase("tg(myh6-cre)2182mds", alleles=self.alleles)[0].mgi_id, "MGI:2386742")
        self.assertEqual(mgi.search_recombinase("Vil1-cre/ERT2", alleles=self.alleles)[0].driver, "Vil1")
        self.assertEqual(mgi.search_recombinase("Nope1-cre", alleles=self.alleles), [])

    def test_report_download_is_cached(self):
        opened = self.serve((FIXTURES / "mgi_recombinase_sample.rpt").read_bytes())
        mgi.search_recombinase("Alb-cre")
        mgi.search_recombinase("Myh6")
        self.assertEqual(opened.call_count, 1)

    def test_unreadable_report_is_a_clear_error(self):
        with self.assertRaises(http.SourceError):
            mgi.parse_report("<html>maintenance</html>")


class EuropePmcTests(OfflineTestCase):
    def test_parses_recorded_search(self):
        self.serve((FIXTURES / "europepmc_myh6_cre.json").read_bytes())
        papers = europepmc.search('"Myh6-cre"', sort="cited")
        self.assertEqual(len(papers), 5)
        self.assertTrue(all(p.pmid.isdigit() and p.url.endswith(f"/{p.pmid}/") for p in papers))
        sent = http._open.call_args.args[0]
        self.assertIn("SRC%3AMED", sent)
        self.assertIn("sort=CITED+desc", sent)

    def test_empty_and_malformed(self):
        self.serve((FIXTURES / "europepmc_empty.json").read_bytes(), b"<html>oops</html>")
        self.assertEqual(europepmc.search("zzqqx cre"), [])
        with self.assertRaisesMessage(http.SourceError, "couldn't read"):
            europepmc.search("another query")


class ImpcTests(OfflineTestCase):
    def test_reads_repository_and_what_you_would_receive(self):
        found = impc.parse_products((FIXTURES / "impc_mfn2.json").read_bytes(), "Mfn2")
        self.assertEqual(found.symbol, "Mfn2")
        mice = [p for p in found.products if p.kind == "mouse"]
        self.assertTrue(mice, "the fixture holds mouse products")
        self.assertEqual(found.products[0].kind, "mouse", "mice are listed before ES cells")
        first = mice[0]
        self.assertEqual(first.repository, "EMMA")
        self.assertEqual(first.mgi_id, "MGI:2442230")
        self.assertTrue(first.order_url.startswith("https://"))
        self.assertIn("C57BL/6N", first.background)
        self.assertEqual(first.kind_label, "live mice or frozen embryos")
        cells = [p for p in found.products if p.kind == "es_cell"]
        self.assertTrue(cells, "ES-cell-only products are kept, with the extra work spelled out")
        self.assertIn("rederivation", cells[0].kind_label)

    def test_a_line_impc_never_made_is_an_empty_answer_not_an_error(self):
        self.serve(b'{"response": {"numFound": 0, "docs": []}}')
        found = impc.search("Vil1")
        self.assertEqual(found.products, [])
        self.assertIn("Vil1", found.impc_url)

    def test_an_unreadable_reply_is_a_clear_error(self):
        with self.assertRaises(http.SourceError):
            impc.parse_products(b"<html>down for maintenance</html>", "Mfn2")

    def test_the_symbol_is_sent_as_an_exact_match(self):
        self.serve(b'{"response": {"docs": []}}')
        impc.search("Mfn2")
        url = http._open.call_args[0][0]
        self.assertIn("marker_symbol", url)
        self.assertIn("Mfn2", url)
        self.assertTrue(url.startswith("https://www.ebi.ac.uk/"))


class PubChemTests(OfflineTestCase):
    def test_a_name_becomes_one_identified_compound(self):
        self.serve((FIXTURES / "pubchem_metformin.json").read_bytes(),
                   (FIXTURES / "pubchem_metformin_synonyms.json").read_bytes())
        compound = pubchem.lookup("metformin")
        self.assertEqual(compound.cid, 4091)
        self.assertEqual(compound.formula, "C4H11N5")
        self.assertEqual(compound.weight, "129.16")
        self.assertTrue(compound.smiles, "PubChem renamed this field; both spellings are read")
        self.assertIn("4091", compound.url)
        self.assertIn("metformin", [name.lower() for name in compound.synonyms])

    def test_a_name_pubchem_does_not_know_says_so(self):
        self.serve(b'{"PropertyTable": {"Properties": []}}')
        with self.assertRaises(http.SourceError):
            pubchem.lookup("syn-not-a-compound")

    def test_losing_the_synonyms_does_not_lose_the_identity(self):
        self.serve((FIXTURES / "pubchem_metformin.json").read_bytes(), b"<html>down</html>")
        compound = pubchem.lookup("metformin")
        self.assertEqual(compound.cid, 4091)
        self.assertEqual(compound.synonyms, [])


class ChemblTests(OfflineTestCase):
    def test_reads_development_status_and_routes(self):
        molecules = chembl.parse_search((FIXTURES / "chembl_metformin.json").read_bytes())
        first = molecules[0]
        self.assertEqual(first.chembl_id, "CHEMBL1431")
        self.assertEqual(first.phase, "approved", "4.0 is shown as a word, not a number")
        self.assertEqual(first.first_approval, 1995)
        self.assertTrue(first.black_box_warning)
        self.assertEqual(first.routes, ["oral"])
        self.assertIn("CHEMBL1431", first.url)

    def test_nothing_found_is_an_empty_answer(self):
        self.serve(b'{"molecules": []}')
        self.assertIsNone(chembl.lookup("syn-not-a-compound"))

    def test_an_unreadable_reply_is_a_clear_error(self):
        with self.assertRaises(http.SourceError):
            chembl.parse_search(b"<html>down for maintenance</html>")


class StockTests(OfflineTestCase):
    def setUp(self):
        super().setUp()
        self.index = stocks.parse_report((FIXTURES / "mgi_disease_model_sample.rpt").read_text())

    def test_an_allele_gives_a_jax_stock_number_and_a_link_to_it(self):
        held = stocks.for_allele("MGI:1934259", index=self.index)
        self.assertTrue(held)
        jax = next(s for s in held if s.repository == "JAX")
        self.assertEqual(jax.full_id, "JAX:002784")
        self.assertEqual(jax.stock_id, "002784")
        self.assertEqual(jax.repository_name, "The Jackson Laboratory")
        self.assertEqual(jax.url, "https://www.jax.org/strain/002784")

    def test_a_gene_gives_the_stocks_holding_any_of_its_alleles(self):
        held = stocks.for_gene("Dhh", index=self.index)
        self.assertTrue(held, "the gene column is read as well as the allele column")
        self.assertTrue(all(s.full_id for s in held))

    def test_the_gene_lookup_ignores_capitalisation(self):
        self.assertEqual(stocks.for_gene("dhh", index=self.index),
                         stocks.for_gene("Dhh", index=self.index))

    def test_a_repository_we_have_no_verified_link_for_goes_to_imsr(self):
        """Better an IMSR search that works than a URL shape nobody checked."""
        stock = stocks._stock("RBRC02428")
        self.assertEqual(stock.full_id, "RBRC02428")
        self.assertIn("findmice.org", stock.url)
        self.assertIn("RBRC02428", stock.url)

    def test_an_allele_not_in_the_report_is_an_empty_answer_not_an_error(self):
        self.assertEqual(stocks.for_allele("MGI:9999999", index=self.index), [])
        self.assertEqual(stocks.for_gene("Syn-not-a-gene", index=self.index), [])

    def test_a_report_in_an_unexpected_shape_is_a_clear_error(self):
        with self.assertRaises(http.SourceError):
            stocks.parse_report("# only comments\n")

    def test_the_big_report_is_downloaded_once_a_day_not_once_a_question(self):
        self.serve((FIXTURES / "mgi_disease_model_sample.rpt").read_bytes())
        first = stocks.for_allele("MGI:1934259")
        second = stocks.for_allele("MGI:3053604")
        self.assertTrue(first and second)
        self.assertEqual(http._open.call_count, 1, "the parsed index is cached, not the 14 MB file")


class RgdTests(OfflineTestCase):
    def test_a_rat_gene_is_identified(self):
        self.serve((FIXTURES / "rgd_mfn2.json").read_bytes())
        gene = rgd.lookup("Mfn2")
        self.assertEqual(gene.rgd_id, 628843)
        self.assertEqual(gene.symbol, "Mfn2")
        self.assertIn("mitofusin", gene.name.lower())
        self.assertIn("628843", gene.url)

    def test_a_gene_rgd_does_not_know_says_so(self):
        self.serve(b"{}")
        with self.assertRaises(http.SourceError):
            rgd.lookup("Syn-not-a-gene")

    def test_an_unreadable_reply_is_a_clear_error(self):
        with self.assertRaises(http.SourceError):
            rgd.parse_gene(b"<html>down</html>", "Mfn2")

    def test_the_rat_species_key_is_sent(self):
        self.serve((FIXTURES / "rgd_mfn2.json").read_bytes())
        rgd.lookup("Mfn2")
        self.assertTrue(http._open.call_args[0][0].endswith("/Mfn2/3"))


class HttpTests(OfflineTestCase):
    def test_refuses_hosts_off_the_allow_list(self):
        with self.assertRaisesMessage(http.SourceError, "isn't an allowed"):
            http.fetch("https://example.com/data")
        with self.assertRaisesMessage(http.SourceError, "isn't an allowed"):
            http.fetch("http://www.ebi.ac.uk/plain-http")

    def test_retries_transient_errors_then_succeeds(self):
        busy = urllib.error.HTTPError("u", 503, "busy", {}, None)
        opened = self.serve(busy, b'{"ok": 1}')
        self.assertEqual(http.fetch("https://www.ebi.ac.uk/x"), b'{"ok": 1}')
        self.assertEqual(opened.call_count, 2)

    def test_source_down_gives_a_clear_error(self):
        self.serve(TimeoutError(), TimeoutError(), TimeoutError())
        with self.assertRaisesMessage(http.SourceError, "couldn't be reached"):
            http.fetch("https://www.ebi.ac.uk/down")
        self.serve(urllib.error.HTTPError("u", 404, "nf", {}, None))
        with self.assertRaisesMessage(http.SourceError, "HTTP 404"):
            http.fetch("https://www.ebi.ac.uk/missing")

    @override_settings(COLONY_EXTERNAL_HOSTS=["www.ebi.ac.uk"])
    def test_allow_list_comes_from_settings(self):
        with self.assertRaises(http.SourceError):
            http.fetch("https://www.informatics.jax.org/anything")

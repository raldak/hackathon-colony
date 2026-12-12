"""Offline tests: every network call is replaced by a recorded response or a simulated failure."""

import urllib.error
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from addons.external_sources import europepmc, http, mgi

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

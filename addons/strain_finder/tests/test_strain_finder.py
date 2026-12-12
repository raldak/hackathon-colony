"""
Strain Finder, offline. Every outside call is replaced with a recorded reply or an error, so these
tests never touch a live site (CLAUDE.md rule 10), and the records they create are synthetic.
"""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from addons.external_sources import http, impc, stocks
from addons.strain_finder import service
from addons.strain_finder.models import WishListEntry
from colony.models import Lab, Locus, Membership, Mouse, Strain

FIXTURES = Path(__file__).resolve().parents[2] / "external_sources" / "tests" / "fixtures"


class FinderTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.lab = Lab.objects.create(name="Synthetic finder lab")
        self.other = Lab.objects.create(name="Someone else's lab")
        self.user = get_user_model().objects.create_user("syn-finder", password="synthetic-pass-1")
        Membership.objects.create(lab=self.lab, user=self.user, role="manager")
        patch = mock.patch.object(http, "_open", side_effect=AssertionError("tests must not call live sites"))
        patch.start()
        self.addCleanup(patch.stop)
        # The stock-number index comes from a 14 MB report; serve the recorded sample instead of
        # queueing it behind every other response.
        index = stocks.parse_report((FIXTURES / "mgi_disease_model_sample.rpt").read_text())
        index_patch = mock.patch.object(stocks, "_index", return_value=index)
        index_patch.start()
        self.addCleanup(index_patch.stop)

    def serve(self, *responses):
        http._open.side_effect = list(responses)

    def client_for(self, user=None):
        client = APIClient()
        client.force_authenticate(user or self.user)
        return client


class SearchTests(FinderTestCase):
    def test_repositories_come_back_with_a_way_to_order(self):
        self.serve((FIXTURES / "impc_mfn2.json").read_bytes())
        found = service.find(self.lab, "Mfn2")
        self.assertEqual(found["gene_symbol"], "Mfn2")
        self.assertTrue(found["repositories"])
        first = found["repositories"][0]
        self.assertEqual(first["repository"], "EMMA")
        self.assertTrue(first["order_url"].startswith("https://"))
        self.assertEqual(found["problems"], [])

    def test_a_cre_line_is_looked_up_by_its_driver_gene(self):
        """Vil1-cre has to become Vil1 before IMPC is asked: IMPC indexes by marker symbol."""
        self.serve(b'{"response": {"docs": []}}', (FIXTURES / "mgi_recombinase_sample.rpt").read_bytes())
        found = service.find(self.lab, "Vil1-cre")
        self.assertEqual(found["gene_symbol"], "Vil1")
        self.assertIn("Vil1", http._open.call_args_list[0][0][0])

    def test_a_gene_comes_back_with_repository_stock_numbers(self):
        """JAX:002784, not just 'a JAX line exists' — sourced from MGI, never from JAX's site."""
        self.serve(b'{"response": {"docs": []}}')
        found = service.find(self.lab, "Dhh")
        jax = [s for s in found["stocks"] if s["repository"] == "JAX"]
        self.assertTrue(jax, "the report holds a JAX stock for this gene")
        self.assertEqual(jax[0]["full_id"], "JAX:002784")
        self.assertEqual(jax[0]["url"], "https://www.jax.org/strain/002784")

    def test_a_gene_with_no_stock_in_the_report_is_not_an_error(self):
        self.serve(b'{"response": {"docs": []}}')
        found = service.find(self.lab, "Syn-not-a-gene")
        self.assertEqual(found["stocks"], [])
        self.assertEqual(found["problems"], [])

    def test_a_source_being_down_keeps_the_rest_of_the_answer(self):
        self.serve(b"<html>maintenance</html>")
        found = service.find(self.lab, "Mfn2")
        self.assertEqual(found["repositories"], [])
        self.assertTrue(found["problems"], "the person is told which source failed")
        self.assertTrue(found["elsewhere"], "the link-outs still work with every source down")

    def test_lines_this_lab_already_has_are_found_first(self):
        strain = Strain.objects.create(lab=self.lab, name="B6.Syn-Mfn2<tm1syn>/Syn",
                                       common_name="Synthetic Mfn2 floxed", background="C57BL/6J")
        Mouse.objects.create(lab=self.lab, uid="SYN-FIND-1", sex="F", strain=strain,
                             dob="2026-01-01", status=Mouse.Status.ALIVE)
        Locus.objects.create(lab=self.lab, symbol="Mfn2", label="Mfn2")
        self.serve(b'{"response": {"docs": []}}')
        found = service.find(self.lab, "Mfn2")
        self.assertEqual([s["name"] for s in found["in_colony"]["strains"]], [strain.name])
        self.assertEqual(found["in_colony"]["strains"][0]["mice"], 1)
        self.assertEqual([loc["symbol"] for loc in found["in_colony"]["loci"]], ["Mfn2"])

    def test_another_labs_strain_is_not_reported_as_already_here(self):
        Strain.objects.create(lab=self.other, name="B6.Syn-Mfn2<tm1syn>/Syn")
        self.serve(b'{"response": {"docs": []}}')
        found = service.find(self.lab, "Mfn2")
        self.assertEqual(found["in_colony"]["strains"], [])

    def test_only_the_query_leaves_the_app(self):
        """No colony record may appear in an outgoing request (CLAUDE.md rule 10)."""
        strain = Strain.objects.create(lab=self.lab, name="B6.SYN-SECRET-STRAIN/Syn",
                                       common_name="SYN-SECRET-COMMON")
        Mouse.objects.create(lab=self.lab, uid="SYN-SECRET-MOUSE", sex="M", strain=strain,
                             dob="2026-01-01", status=Mouse.Status.ALIVE)
        self.serve(b'{"response": {"docs": []}}')
        service.find(self.lab, "Mfn2")
        sent = " ".join(call[0][0] for call in http._open.call_args_list)
        for secret in ("SECRET-STRAIN", "SECRET-COMMON", "SECRET-MOUSE", "Synthetic finder lab"):
            self.assertNotIn(secret, sent)

    def test_an_empty_or_huge_query_is_refused_before_any_request(self):
        for bad in ("", "   ", "x" * (service.MAX_QUERY + 1)):
            with self.assertRaises(service.QueryRejected):
                service.find(self.lab, bad)
        http._open.assert_not_called()


class SearchApiTests(FinderTestCase):
    def test_the_endpoint_answers_and_needs_a_lab(self):
        self.serve((FIXTURES / "impc_mfn2.json").read_bytes())
        response = self.client_for().get(f"/api/strain-finder/?q=Mfn2&lab={self.lab.id}")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["repositories"])

    def test_a_lab_the_user_is_not_in_is_refused(self):
        response = self.client_for().get(f"/api/strain-finder/?q=Mfn2&lab={self.other.id}")
        self.assertEqual(response.status_code, 400)
        http._open.assert_not_called()

    def test_an_unusable_query_is_a_readable_400(self):
        response = self.client_for().get(f"/api/strain-finder/?q=&lab={self.lab.id}")
        self.assertEqual(response.status_code, 400)
        self.assertIn("gene", response.json()["detail"])


class WishListTests(FinderTestCase):
    def body(self, **extra):
        return {"lab": self.lab.id, "symbol": "Mfn2", "allele_name": "tm1a(EUCOMM)Wtsi",
                "repository": "EMMA", "form": "live mice or frozen embryos",
                "why": "conditional-ready, matches the floxed line we run", **extra}

    def test_saving_a_line_records_who_asked_for_it(self):
        response = self.client_for().post("/api/wish-list/", self.body(), format="json")
        self.assertEqual(response.status_code, 201, response.content)
        entry = WishListEntry.objects.get()
        self.assertEqual(entry.added_by, self.user)
        self.assertEqual(entry.status, WishListEntry.Status.WANTED)
        self.assertEqual(response.json()["status_label"], "Wanted")

    def test_the_same_line_from_the_same_repository_is_not_saved_twice(self):
        client = self.client_for()
        client.post("/api/wish-list/", self.body(), format="json")
        again = client.post("/api/wish-list/", self.body(), format="json")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(WishListEntry.objects.count(), 1)

    def test_a_line_moves_from_wanted_to_ordered_to_arrived(self):
        client = self.client_for()
        entry_id = client.post("/api/wish-list/", self.body(), format="json").json()["id"]
        for status in ("requested", "arrived"):
            response = client.patch(f"/api/wish-list/{entry_id}/", {"status": status}, format="json")
            self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(WishListEntry.objects.get().status, "arrived")

    def test_another_labs_wish_list_is_invisible(self):
        WishListEntry.objects.create(lab=self.other, symbol="Syn-other")
        rows = self.client_for().get("/api/wish-list/").json()["results"]
        self.assertEqual(rows, [])


class SymbolTests(FinderTestCase):
    def test_driver_suffixes_are_stripped_for_the_repository_lookup(self):
        for query, expected in [("Vil1-cre", "Vil1"), ("Myh6-CreERT2", "Myh6"), ("Mfn2", "Mfn2"),
                                ("Alb-Cre floxed line", "Alb")]:
            self.assertEqual(service._gene_symbol(query), expected)

    def test_the_impc_link_is_built_from_the_gene_symbol(self):
        self.assertIn("Mfn2", impc.IMPC_GENE_URL.format(symbol="Mfn2"))


class RatWorkspaceTests(FinderTestCase):
    """A rat workspace must not quietly answer with mouse data."""

    def setUp(self):
        super().setUp()
        self.rats = Lab.objects.create(name="Synthetic rat workspace", species="rat")
        Membership.objects.create(lab=self.rats, user=self.user, role="manager")

    def test_mouse_only_sources_are_skipped_and_explained(self):
        self.serve((FIXTURES / "rgd_mfn2.json").read_bytes())
        found = service.find(self.rats, "Mfn2")
        self.assertEqual(found["species"]["key"], "rat")
        self.assertEqual(found["repositories"], [])
        self.assertEqual(found["stocks"], [])
        self.assertTrue(found["not_covered"], "silence would read as 'no line exists'")
        self.assertIn("mice only", " ".join(found["not_covered"]))
        http._open.assert_called_once()      # RGD only; IMPC and MGI were never asked

    def test_a_rat_gene_is_identified_through_rgd(self):
        self.serve((FIXTURES / "rgd_mfn2.json").read_bytes())
        found = service.find(self.rats, "Mfn2")
        self.assertEqual(found["gene"]["symbol"], "Mfn2")
        self.assertEqual(found["gene"]["rgd_id"], 628843)
        self.assertIn("rgd.mcw.edu", found["gene"]["url"])
        self.assertEqual(found["problems"], [])

    def test_the_link_outs_are_the_rat_ones(self):
        self.serve((FIXTURES / "rgd_mfn2.json").read_bytes())
        found = service.find(self.rats, "Mfn2")
        names = [link["name"] for link in found["elsewhere"]]
        self.assertIn("RGD", names)
        self.assertIn("RRRC", names)
        self.assertNotIn("IMSR", names, "IMSR is a mouse resource")
        self.assertNotIn("IMPC", names)

    def test_a_cre_search_in_rats_does_not_reach_for_the_mouse_report(self):
        self.serve((FIXTURES / "rgd_mfn2.json").read_bytes())
        service.find(self.rats, "Vil1-cre")
        for call in http._open.call_args_list:
            self.assertNotIn("informatics.jax.org", call[0][0])

    def test_rat_husbandry_defaults_replace_the_mouse_ones(self):
        self.assertEqual(self.rats.policy.gestation_days, 22)
        self.assertEqual(self.lab.policy.gestation_days, 19)

    def test_a_workspace_can_still_override_the_species_defaults(self):
        self.rats.config = {"policy": {"gestation_days": 23}}
        self.rats.save()
        self.assertEqual(self.rats.policy.gestation_days, 23)
        self.assertEqual(self.rats.policy.max_adults_per_cage, 2, "other rat defaults survive")

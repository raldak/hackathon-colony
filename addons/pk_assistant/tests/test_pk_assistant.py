"""
PK assistant tests. Nothing here reaches Bedrock or any outside site: the model is a stand-in and
the sources are served from recorded fixtures.

The things most worth testing are the refusals — a dose with no citation must not survive, a rat
dose must not become a mouse dose, and nothing may be written to the colony.
"""

from __future__ import annotations

from pathlib import Path
from unittest import mock
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from addons.external_sources import europepmc, pubchem
from addons.line_explorer.tests.fake_model import Block, FakeClient, Reply, answer, tool_use
from addons.pk_assistant import service
from colony.models import Lab, Membership, Mouse, Strain
from colony_core import species as species_table

FIXTURES = Path(__file__).resolve().parents[2] / "external_sources" / "tests" / "fixtures"
CID = "CID:4091"
PMID = "PMID:24766806"          # first record in the recorded Europe PMC search


class PkTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.lab = Lab.objects.create(name="Synthetic PK lab")
        self.user = get_user_model().objects.create_user("syn-pk", password="synthetic-pass-2")
        Membership.objects.create(lab=self.lab, user=self.user, role="manager")
        self.compound = pubchem.parse_properties((FIXTURES / "pubchem_metformin.json").read_bytes(),
                                                 "metformin")
        self.papers = europepmc.parse_results((FIXTURES / "europepmc_myh6_cre.json").read_bytes())
        no_network = patch("addons.external_sources.http._open",
                           side_effect=AssertionError("a test tried to reach the network"))
        no_network.start()
        self.addCleanup(no_network.stop)
        for target, value in (("addons.external_sources.pubchem.lookup", self.compound),
                              ("addons.external_sources.europepmc.search", self.papers),
                              ("addons.external_sources.chembl.search", [])):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_model(self, replies, compound="metformin"):
        client = FakeClient(replies)
        with patch("addons.assistant_core.loop.bedrock.client", return_value=client):
            return service.explore(compound), client

    def dose(self, **extra):
        return {"statement": "10 mg/kg once daily for 14 days", "species": "mouse",
                "strain": "male C57BL/6J", "route": "intraperitoneal", "vehicle": "saline",
                "purpose": "metabolic study", "tolerability": "", "citations": [PMID], **extra}

    def reply(self, **extra):
        fields = {"compound": "metformin",
                  "identity": [{"statement": "C4H11N5, 129.16 g/mol", "citations": [CID]}],
                  "summary": "Usually given intraperitoneally or in drinking water.",
                  "doses": [self.dose()], "pk": [], "cautions": [], "gaps": [], "key_papers": []}
        fields.update(extra)
        # Built directly: the tool's own argument is called "name", which tool_use() also uses.
        look_up = Block(type="tool_use", name="identify_compound",
                        input={"name": "metformin"}, id="tu_pk_1")
        # Both lookups happen before the answer, so the PMIDs the doses cite are on record.
        search = tool_use("search_literature", query="metformin pharmacokinetics mouse")
        return [Reply([look_up, search]),
                Reply([answer(**fields)])]


class GroundingTests(PkTestCase):
    def test_a_compound_id_counts_as_a_citation(self):
        payload, _ = self.run_model(self.reply())
        identity = payload["answer"]["identity"][0]
        self.assertEqual(identity["citations"], [CID])
        self.assertTrue(identity["supported"])
        self.assertEqual(payload["flagged_citations"], [])

    def test_an_invented_pmid_on_a_dose_is_stripped_and_the_dose_marked_unsupported(self):
        payload, _ = self.run_model(self.reply(doses=[self.dose(citations=["PMID:99999999"])]))
        shown = payload["answer"]["doses"][0]
        self.assertEqual(shown["citations"], [])
        self.assertFalse(shown["supported"], "an uncited dose must never read as supported")
        self.assertTrue(any("99999999" in p for p in payload["flagged_citations"]))

    def test_only_the_compound_name_and_public_data_are_sent(self):
        """CLAUDE.md rule 10: no colony record may appear in anything we send out."""
        strain = Strain.objects.create(lab=self.lab, name="B6.SYN-SECRET-STRAIN/Syn")
        Mouse.objects.create(lab=self.lab, uid="SYN-SECRET-MOUSE", sex="M", strain=strain,
                             dob="2026-01-01", status=Mouse.Status.ALIVE)
        _, client = self.run_model(self.reply())
        sent = client.sent_text()
        for secret in ("SECRET-STRAIN", "SECRET-MOUSE", "Synthetic PK lab", "syn-pk"):
            self.assertNotIn(secret, sent)
        self.assertIn("metformin", sent)

    def test_a_compound_name_that_is_too_short_or_too_long_is_refused(self):
        for bad in ("", " ", "x", "y" * (service.MAX_COMPOUND + 1)):
            with self.assertRaises(service.QuestionRejected):
                service.explore(bad)


class DraftTests(PkTestCase):
    def draft(self, doses, **kwargs):
        return service.draft_groups({"compound": "metformin", "doses": doses,
                                     "pk": [], "cautions": []}, **kwargs)

    def supported(self, **extra):
        return {**self.dose(**extra), "supported": True}

    def test_a_draft_has_a_vehicle_control_and_the_dose_levels(self):
        draft = self.draft([self.supported(), self.supported(statement="100 mg/kg once daily")])
        names = [g["name"] for g in draft["groups"]]
        self.assertEqual(names[0], "Vehicle")
        self.assertTrue(draft["groups"][0]["is_control"])
        self.assertEqual(len(names), 3, "a control plus the lowest and highest published dose")
        self.assertEqual(draft["groups"][1]["dose"], 10.0)
        self.assertEqual(draft["groups"][2]["dose"], 100.0)
        self.assertEqual(draft["groups"][1]["dose_units"], "mg/kg")

    def test_every_drafted_dose_carries_the_citation_it_came_from(self):
        draft = self.draft([self.supported()])
        dosed = [g for g in draft["groups"] if not g["is_control"]]
        self.assertTrue(dosed)
        for group in dosed:
            self.assertEqual(group["citations"], [PMID])
        self.assertEqual(draft["basis"][0]["citations"], [PMID])

    def test_an_uncited_dose_is_never_drafted(self):
        """The citation check is what makes a draft trustworthy; without it, nothing is proposed."""
        draft = self.draft([{**self.dose(citations=[]), "supported": False}])
        self.assertEqual(draft["groups"], [])
        self.assertTrue(draft["warnings"])

    def test_a_rat_dose_does_not_become_a_mouse_dose(self):
        draft = self.draft([{**self.dose(species="rat", statement="50 mg/kg"), "supported": True}])
        self.assertEqual(draft["groups"], [], "other species must not be carried across silently")
        self.assertTrue(any("no cited mouse dose" in w.lower() for w in draft["warnings"]))

    def test_a_dose_with_no_readable_amount_is_reported_not_guessed(self):
        draft = self.draft([self.supported(statement="given to tolerance")])
        self.assertEqual(draft["groups"], [])
        self.assertTrue(any("mg/kg" in w for w in draft["warnings"]))

    def test_the_draft_always_says_a_person_must_check_it_against_the_protocol(self):
        draft = self.draft([self.supported()])
        joined = " ".join(draft["confirm_before_use"]).lower()
        self.assertIn("iacuc", joined)
        self.assertIn("not an approval", joined)

    def test_the_volume_guidance_is_offered_for_the_route_and_labelled_as_not_yours(self):
        draft = self.draft([self.supported(route="intraperitoneal")])
        volume = " ".join(draft["confirm_before_use"])
        self.assertIn("10 mL/kg", volume)
        self.assertIn("your protocol may be stricter", volume.lower())

    def test_reported_toxicity_is_carried_into_the_warnings(self):
        draft = self.draft([self.supported(tolerability="weight loss at this dose")])
        self.assertTrue(any("weight loss" in w for w in draft["warnings"]))

    def test_a_draft_uses_one_route_and_says_which_it_set_aside(self):
        """Mixing a chow dose with a gavage dose makes a table that looks fine and is nonsense."""
        draft = self.draft([self.supported(statement="10 mg/kg", route="oral gavage", vehicle="water"),
                            self.supported(statement="300 mg/kg", route="oral gavage", vehicle="water"),
                            self.supported(statement="150 mg/kg/day equivalent", route="chow")])
        self.assertEqual(draft["route"], "oral gavage")
        self.assertEqual({g["route"] for g in draft["groups"]}, {"oral gavage"})
        self.assertEqual([g["dose"] for g in draft["groups"] if not g["is_control"]], [10.0, 300.0])
        self.assertEqual(draft["set_aside"], [{"route": "chow", "doses": 1}])
        self.assertIn("not transferable between routes", " ".join(draft["warnings"]).lower())

    def test_a_missing_vehicle_is_flagged(self):
        draft = self.draft([self.supported(vehicle="")])
        self.assertIn("vehicle", " ".join(draft["warnings"]).lower())

    def test_a_vehicle_the_abstract_did_not_state_is_treated_as_no_vehicle(self):
        """'Not specified in abstract' must not end up in the vehicle column as if it were one."""
        draft = self.draft([self.supported(vehicle="Not specified in abstract")])
        self.assertEqual([g["vehicle"] for g in draft["groups"]], ["", ""])
        self.assertIn("vehicle", " ".join(draft["warnings"]).lower())

    def test_an_approximate_amount_is_marked_as_an_estimate(self):
        draft = self.draft([self.supported(statement="approximately 150 mg/kg/day equivalent")])
        self.assertIn("is an estimate in the source", " ".join(draft["warnings"]))


class ApiTests(PkTestCase):
    def client_for(self):
        client = APIClient()
        client.force_authenticate(self.user)
        return client

    def test_the_endpoint_answers_with_a_draft_and_writes_nothing(self):
        before = Strain.objects.count()
        client = FakeClient(self.reply())
        with patch("addons.assistant_core.loop.bedrock.client", return_value=client):
            response = self.client_for().post("/api/pk-assistant/",
                                              {"compound": "metformin", "lab": self.lab.id},
                                              format="json")
        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertTrue(payload["draft"]["groups"])
        self.assertTrue(payload["draft"]["confirm_before_use"])
        self.assertEqual(Strain.objects.count(), before, "the assistant must not write to the colony")

    def test_a_user_outside_the_lab_is_refused_before_the_model_is_called(self):
        outsider = get_user_model().objects.create_user("syn-outsider", password="synthetic-pass-3")
        client = APIClient()
        client.force_authenticate(outsider)
        with patch("addons.assistant_core.loop.bedrock.client",
                   side_effect=AssertionError("the model must not be called")):
            response = client.post("/api/pk-assistant/",
                                   {"compound": "metformin", "lab": self.lab.id}, format="json")
        self.assertIn(response.status_code, (400, 403))


class RouteCodeTests(PkTestCase):
    def test_a_published_route_becomes_the_code_a_group_stores(self):
        for route, code in [("oral gavage", "po"), ("intraperitoneal", "ip"), ("i.p. injection", "ip"),
                            ("intravenous", "iv"), ("subcutaneous", "sc"), ("in chow", "diet"),
                            ("drinking water", "diet"), ("topical", "topical")]:
            self.assertEqual(service._route_code(route), code, route)

    def test_a_route_we_do_not_recognise_stays_no_dosing_rather_than_guessing(self):
        self.assertEqual(service._route_code("intracerebroventricular"), "none")
        self.assertEqual(service._route_code(""), "none")

    def test_drafted_fields_fit_the_columns_they_will_be_saved_into(self):
        long_statement = "10 mg/kg " + "given on a very long schedule " * 10
        draft = service.draft_groups(
            {"compound": "metformin",
             "doses": [{**self.dose(statement=long_statement), "supported": True}]})
        for group in draft["groups"]:
            self.assertLessEqual(len(group["name"]), 80)
            self.assertLessEqual(len(group["schedule"]), 120)
            self.assertLessEqual(len(group["vehicle"]), 120)
        self.assertEqual(draft["groups"][1]["route_code"], "ip")


class SpeciesTests(PkTestCase):
    """A rat workspace asks about rats, and drafts from rat doses only."""

    def rat_answer(self):
        return {"compound": "metformin", "pk": [], "cautions": [],
                "doses": [{**self.dose(species="rat", statement="100 mg/kg",
                                       route="oral gavage"), "supported": True},
                          {**self.dose(species="mouse", statement="10 mg/kg",
                                       route="oral gavage"), "supported": True}]}

    def test_a_rat_workspace_drafts_from_the_rat_dose(self):
        draft = service.draft_groups(self.rat_answer(), species_key="rat")
        doses = [g["dose"] for g in draft["groups"] if not g["is_control"]]
        self.assertEqual(doses, [100.0], "the mouse dose must not be carried across")

    def test_a_mouse_workspace_drafts_from_the_mouse_dose(self):
        draft = service.draft_groups(self.rat_answer(), species_key="mouse")
        doses = [g["dose"] for g in draft["groups"] if not g["is_control"]]
        self.assertEqual(doses, [10.0])

    def test_the_question_names_the_species(self):
        _, client = self.run_model(self.reply())
        self.assertIn("mice", client.sent_text())

    def test_a_rat_workspace_asks_about_rats(self):
        client = FakeClient(self.reply())
        with mock.patch("addons.assistant_core.loop.bedrock.client", return_value=client):
            service.explore("metformin", species=species_table.RAT, use_cache=False)
        sent = client.sent_text()
        self.assertIn("rats", sent)
        self.assertIn("Rattus norvegicus", sent)

    def test_the_cache_does_not_hand_a_rat_answer_to_a_mouse_workspace(self):
        client = FakeClient(self.reply())
        with mock.patch("addons.assistant_core.loop.bedrock.client", return_value=client):
            service.explore("metformin", species=species_table.RAT)
        second = FakeClient(self.reply())
        with mock.patch("addons.assistant_core.loop.bedrock.client", return_value=second):
            payload = service.explore("metformin", species=species_table.MOUSE)
        self.assertFalse(payload["cached"], "species is part of the cache key")

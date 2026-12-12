"""
Line Explorer tests. Nothing here reaches Bedrock or any outside site:
the model is a stand-in, and the sources are served from recorded fixtures.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase

from addons.external_sources import europepmc, mgi, stocks

from .fake_model import FakeClient, Reply, answer, text, tool_use

FIXTURES = Path(__file__).resolve().parents[2] / "external_sources" / "tests" / "fixtures"
ALB_CREERT2 = "MGI:7446725"        # Tg(Alb-cre/ERT2)#Nor, detected in liver & biliary system
FIXTURE_PMID = "PMID:24766806"     # first record in the recorded Europe PMC search


class LineExplorerTest(TestCase):
    """Sources come from fixtures; the model is a stand-in. No live call can happen."""

    def setUp(self):
        cache.clear()
        self.alleles = mgi.parse_report((FIXTURES / "mgi_recombinase_sample.rpt").read_text())
        self.papers = europepmc.parse_results((FIXTURES / "europepmc_myh6_cre.json").read_bytes())
        no_network = patch("addons.external_sources.http._open",
                           side_effect=AssertionError("a test tried to reach the network"))
        no_network.start()
        self.addCleanup(no_network.stop)
        self.stock_index = stocks.parse_report((FIXTURES / "mgi_disease_model_sample.rpt").read_text())
        for target, value in (("addons.external_sources.stocks._index", self.stock_index),
                              ("addons.external_sources.mgi._report", self.alleles),
                              ("addons.external_sources.europepmc.search", self.papers)):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_model(self, replies: list[Reply]):
        """Run one question against queued model replies. Returns (payload, fake client)."""
        from addons.line_explorer.service import explore

        client = FakeClient(replies)
        with patch("addons.assistant_core.loop.bedrock.client", return_value=client):
            return explore("where is Alb-cre/ERT2 active?"), client

    def test_invented_citation_is_stripped_and_flagged(self):
        """A PMID the sources never returned must not reach the researcher as a citation."""
        payload, _ = self.run_model([
            Reply([tool_use("mgi_recombinase", query="Alb")]),
            Reply([answer(
                line="Tg(Alb-cre/ERT2)#Nor",
                summary="A tamoxifen-inducible Cre driven by the albumin promoter.",
                activity=[{"statement": "Activity in liver and biliary system.",
                           "citations": [ALB_CREERT2]},
                          {"statement": "Also recombines in pancreas.",
                           "citations": ["PMID:99999999"]}],     # never returned by any tool
                caveats=[], gaps=[], key_papers=[])]),
        ])
        activity = payload["answer"]["activity"]
        self.assertEqual(activity[0]["citations"], [ALB_CREERT2])
        self.assertTrue(activity[0]["supported"])
        self.assertEqual(activity[1]["citations"], [])
        self.assertFalse(activity[1]["supported"], "an invented citation must not count as support")
        self.assertTrue(any("99999999" in p for p in payload["flagged_citations"]))

    def test_only_the_question_and_public_data_are_sent(self):
        """CLAUDE.md rule 10: no colony record may appear in anything we send out.

        Real records exist in the database while the question runs; none of their identifiers may
        turn up in the request. All synthetic: no lab's real names belong in a test.
        """
        from colony.models import Cage, Lab, Mouse

        lab = Lab.objects.create(name="Synthetic test lab")
        cage = Cage.objects.create(lab=lab, barcode="SYN-CAGE-404", opened_on="2026-01-01")
        mouse = Mouse.objects.create(lab=lab, uid="SYN-MOUSE-404", sex="F", cage=cage)

        payload, client = self.run_model([
            Reply([answer(line="Tg(Alb-cre/ERT2)#Nor", summary="A liver Cre.",
                          activity=[], caveats=[], gaps=[], key_papers=[])]),
        ])
        sent = client.sent_text()
        for identifier in (lab.name, cage.barcode, mouse.uid):
            self.assertNotIn(identifier, sent, f"{identifier!r} must never be sent to the model")
        self.assertIn("Alb-cre/ERT2", sent, "the researcher's own question is what we send")
        self.assertEqual(payload["answer"]["line"], "Tg(Alb-cre/ERT2)#Nor")

    def test_honest_when_nothing_is_found(self):
        """An empty search must not become an invented answer."""
        with patch("addons.external_sources.mgi._report", return_value=[]):
            payload, _ = self.run_model([
                Reply([tool_use("mgi_recombinase", query="Nosuchgene")]),
                Reply([answer(line="Nosuchgene-cre",
                              summary="No recombinase allele for this driver was found in MGI.",
                              activity=[], caveats=[],
                              gaps=["No MGI record; confirm the gene symbol is correct."],
                              key_papers=[])]),
            ])
        self.assertEqual(payload["answer"]["activity"], [])
        self.assertEqual(payload["sources"]["alleles"], [])
        self.assertTrue(payload["answer"]["gaps"])

    def test_source_failure_is_handed_back_to_the_model(self):
        """A failing source becomes a tool error the model can react to, not a crash."""
        from addons.external_sources.http import SourceError

        with patch("addons.external_sources.mgi._report", side_effect=SourceError("MGI is down")):
            payload, client = self.run_model([
                Reply([tool_use("mgi_recombinase", query="Alb")]),
                Reply([answer(line="Alb-cre/ERT2", summary="MGI could not be reached.",
                              activity=[], caveats=[],
                              gaps=["MGI was unavailable; re-run this question later."],
                              key_papers=[])]),
            ])
        results = [block for message in client.requests[1]["messages"]
                   if isinstance(message.get("content"), list)
                   for block in message["content"]
                   if isinstance(block, dict) and block.get("type") == "tool_result"]
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["is_error"])
        self.assertIn("MGI is down", results[0]["content"])
        self.assertIn("error", payload["searches"][0])

    def test_answers_are_cached_per_question(self):
        """The same question must not pay for the model twice."""
        from addons.line_explorer.service import explore

        reply = Reply([answer(line="Tg(Alb-cre/ERT2)#Nor", summary="A liver Cre.",
                              activity=[], caveats=[], gaps=[], key_papers=[])])
        client = FakeClient([reply])        # one reply only: a second call would raise
        with patch("addons.assistant_core.loop.bedrock.client", return_value=client):
            first = explore("where is Alb-cre/ERT2 active?")
            second = explore("Where is  Alb-cre/ERT2   active?")      # same, different spacing
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(len(client.requests), 1)

    def test_the_endpoint_needs_a_lab_and_accepts_viewers(self):
        from django.contrib.auth import get_user_model
        from colony.models import Lab, Membership

        lab = Lab.objects.create(name="Test lab")
        user = get_user_model().objects.create_user("viewer-user", password="pw-for-tests")
        Membership.objects.create(lab=lab, user=user, role="viewer")
        self.client.force_login(user)

        reply = Reply([answer(line="Tg(Alb-cre/ERT2)#Nor", summary="A liver Cre.",
                              activity=[], caveats=[], gaps=[], key_papers=[])])
        with patch("addons.assistant_core.loop.bedrock.client", return_value=FakeClient([reply])):
            ok = self.client.post("/api/line-explorer/",
                                  {"question": "where is Alb-cre/ERT2 active?", "lab": lab.pk},
                                  content_type="application/json")
            empty = self.client.post("/api/line-explorer/", {"question": " ", "lab": lab.pk},
                                     content_type="application/json")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["answer"]["line"], "Tg(Alb-cre/ERT2)#Nor")
        self.assertEqual(empty.status_code, 400)

    def test_the_endpoint_turns_away_people_outside_the_lab(self):
        from django.contrib.auth import get_user_model
        from colony.models import Lab

        lab = Lab.objects.create(name="Someone else's lab")
        outsider = get_user_model().objects.create_user("outsider", password="pw-for-tests")
        self.client.force_login(outsider)
        response = self.client.post("/api/line-explorer/",
                                    {"question": "where is Alb-cre active?", "lab": lab.pk},
                                    content_type="application/json")
        self.assertIn(response.status_code, (400, 403))

    def test_a_model_that_keeps_searching_is_asked_to_answer_before_the_cap(self):
        """What the live run hit: 8 steps of searching and no answer. Now we ask for one in time."""
        from django.test import override_settings

        searches = [Reply([tool_use("mgi_recombinase", query="Alb")]) for _ in range(3)]
        finish = Reply([answer(line="Tg(Alb-cre/ERT2)#Nor", summary="Liver Cre.",
                               activity=[], caveats=[],
                               gaps=["Ran out of searches before checking germline activity."],
                               key_papers=[])])
        with override_settings(COLONY_ASSISTANT_MAX_TURNS=4):
            payload, client = self.run_model([*searches, finish])

        # On the second-to-last step the loop must tell the model to wrap up.
        nudges = [block for request in client.requests
                  for message in request["messages"] if isinstance(message.get("content"), list)
                  for block in message["content"]
                  if isinstance(block, dict) and block.get("type") == "text"]
        self.assertEqual(len(nudges), 1, "exactly one wrap-up prompt, on the last step")
        self.assertIn("last step", nudges[0]["text"])
        self.assertTrue(payload["answer"]["gaps"])

    def test_a_question_that_never_submits_an_answer_fails_cleanly(self):
        from addons.assistant_core.loop import AssistantError

        with self.assertRaises(AssistantError):
            self.run_model([Reply([text("I think so.")], stop_reason="end_turn"),
                            Reply([text("Still thinking.")], stop_reason="end_turn")])

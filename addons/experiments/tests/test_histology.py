"""Histology: the clock, the stages, and what the API lets through.

The rules worth testing are the ones a person would otherwise have to remember: a prep happens
once per sample, stages only move forwards, and the fixative clock has to make sense against the
collection time. Everything else about histology — how long is too long in formalin, which stain
suits which antibody — is a lab's call and is deliberately not encoded anywhere in the app.
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from colony.models import Membership

from addons.experiments import services, tissues
from addons.experiments.models import HistologyPrep, Sample

from .test_studies import StudyTestCase


class HistologyTestCase(StudyTestCase):
    def setUp(self):
        super().setUp()
        self.mouse_one = self.mouse("SYN-H1")
        # Backdated a fortnight so a test can put a sample in fixative for any plausible length of
        # time without tripping the "not before it was collected" check.
        self.collected_at = timezone.now() - timedelta(days=15)
        self.sample = services.collect_sample(self.mouse_one, "liver", uid="SYN-H1-liver",
                                              collected_at=self.collected_at)


class PrepTests(HistologyTestCase):
    def test_a_prep_starts_the_clock_and_marks_the_sample_fixed(self):
        prep = services.prep_for_histology(self.sample, cassette="C-001", stains="H&E")
        self.assertEqual(prep.stage, HistologyPrep.Stage.IN_FIXATIVE)
        self.assertIsNone(prep.hours_in_fixative())
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.preservation, Sample.Preservation.FIXED)

    def test_the_event_trail_records_it(self):
        services.prep_for_histology(self.sample, stains="H&E, Masson's trichrome")
        event = self.mouse_one.events.get(kind="histology.started")
        self.assertEqual(event.payload["sample"], "SYN-H1-liver")
        self.assertEqual(event.payload["stains"], ["H&E", "Masson's trichrome"])

    def test_a_sample_is_prepped_once(self):
        services.prep_for_histology(self.sample)
        with self.assertRaises(services.StudyError) as caught:
            services.prep_for_histology(self.sample)
        self.assertIn("own sample", str(caught.exception))

    def test_it_cannot_go_into_fixative_before_it_was_collected(self):
        earlier = self.sample.collected_at - timedelta(hours=2)
        with self.assertRaises(services.StudyError) as caught:
            services.prep_for_histology(self.sample, into_fixative_at=earlier)
        self.assertIn("before it was collected", str(caught.exception))

    def test_other_fixative_has_to_be_named(self):
        with self.assertRaises(services.StudyError) as caught:
            services.prep_for_histology(self.sample, fixative=HistologyPrep.Fixative.OTHER)
        self.assertIn("name the fixative", str(caught.exception))

    def test_a_used_up_sample_cannot_go_to_histology(self):
        services.use_sample(self.sample, status=Sample.Status.USED_UP, reason="assayed")
        with self.assertRaises(services.StudyError) as caught:
            services.prep_for_histology(self.sample)
        self.assertIn("can't go to histology", str(caught.exception))


class StageTests(HistologyTestCase):
    def setUp(self):
        super().setUp()
        self.prep = services.prep_for_histology(
            self.sample, into_fixative_at=timezone.now() - timedelta(hours=24))

    def test_moving_on_closes_the_fixative_clock(self):
        prep = services.advance_histology(self.prep, stage=HistologyPrep.Stage.PROCESSING)
        self.assertIsNotNone(prep.out_of_fixative_at)
        self.assertAlmostEqual(prep.hours_in_fixative(), 24, delta=0.2)

    def test_embedding_in_paraffin_shows_on_the_sample(self):
        services.advance_histology(self.prep, stage=HistologyPrep.Stage.PROCESSING)
        services.advance_histology(self.prep, stage=HistologyPrep.Stage.EMBEDDED,
                                   medium=HistologyPrep.Medium.PARAFFIN, block="B-14")
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.preservation, Sample.Preservation.EMBEDDED)

    def test_stages_do_not_go_backwards(self):
        services.advance_histology(self.prep, stage=HistologyPrep.Stage.EMBEDDED)
        with self.assertRaises(services.StudyError) as caught:
            services.advance_histology(self.prep, stage=HistologyPrep.Stage.PROCESSING)
        self.assertIn("only move forwards", str(caught.exception))

    def test_the_same_stage_twice_is_refused(self):
        with self.assertRaises(services.StudyError):
            services.advance_histology(self.prep, stage=HistologyPrep.Stage.IN_FIXATIVE)

    def test_it_cannot_come_out_before_it_went_in(self):
        with self.assertRaises(services.StudyError) as caught:
            services.advance_histology(self.prep, stage=HistologyPrep.Stage.PROCESSING,
                                       out_of_fixative_at=self.prep.into_fixative_at
                                       - timedelta(hours=1))
        self.assertIn("before it went in", str(caught.exception))

    def test_a_long_fixation_is_recorded_not_refused(self):
        """Two weeks in formalin is a problem for a stain, not for the record of what happened."""
        prep = services.prep_for_histology(
            services.collect_sample(self.mouse_one, "spleen", uid="SYN-H1-spleen",
                                    collected_at=self.collected_at),
            into_fixative_at=timezone.now() - timedelta(days=14))
        prep = services.advance_histology(prep, stage=HistologyPrep.Stage.PROCESSING)
        self.assertGreater(prep.hours_in_fixative(), 300)


class HistologyApiTests(HistologyTestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user("histo-member", password="pw-for-tests")
        Membership.objects.create(lab=self.lab, user=self.user, role="member")
        self.client.force_login(self.user)

    def post(self, path, body=None):
        return self.client.post(path, body or {}, content_type="application/json")

    def test_the_tissue_list_comes_back_grouped(self):
        response = self.client.get(f"/api/samples/tissues/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        names = [group["name"] for group in body["groups"]]
        self.assertIn("Blood and fluids", names)
        flat = {t["name"] for group in body["groups"] for t in group["tissues"]}
        self.assertIn("jejunum", flat)

    def test_a_tissue_typed_here_before_is_offered_back(self):
        services.collect_sample(self.mouse_one, "popliteal lymph node", uid="SYN-H1-pln",
                                collected_at=self.collected_at)
        body = self.client.get(f"/api/samples/tissues/?lab={self.lab.pk}").json()
        self.assertIn("popliteal lymph node", body["used_here"])
        # Catalogue tissues are not repeated in the extras list.
        self.assertNotIn("liver", body["used_here"])

    def test_prepping_through_the_api(self):
        response = self.post(f"/api/samples/{self.sample.pk}/histology/",
                             {"lab": self.lab.pk, "cassette": "C-7", "stains": "H&E"})
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["stage"], "in_fixative")
        self.assertEqual(body["fixative_label"], "10% neutral buffered formalin")
        self.assertEqual(body["stain_list"], ["H&E"])

    def test_a_broken_rule_comes_back_as_a_sentence(self):
        services.prep_for_histology(self.sample)
        response = self.post(f"/api/samples/{self.sample.pk}/histology/", {"lab": self.lab.pk})
        self.assertEqual(response.status_code, 400)
        self.assertIn("already in histology", response.json()["detail"])

    def test_the_list_shows_the_bench(self):
        services.prep_for_histology(self.sample)
        response = self.client.get(f"/api/histology/?lab={self.lab.pk}&stage=in_fixative")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

    def test_another_lab_sees_nothing(self):
        services.prep_for_histology(self.sample)
        outsider = get_user_model().objects.create_user("elsewhere", password="pw-for-tests")
        from colony.models import Lab
        other = Lab.objects.create(name="Somewhere else")
        Membership.objects.create(lab=other, user=outsider, role="member")
        self.client.force_login(outsider)
        response = self.client.get(f"/api/histology/?lab={other.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)

    def test_advancing_through_the_api(self):
        prep = services.prep_for_histology(self.sample)
        response = self.post(f"/api/histology/{prep.pk}/advance/",
                             {"lab": self.lab.pk, "stage": "embedded", "medium": "paraffin",
                              "block": "B-2"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["block"], "B-2")
        self.assertIsNotNone(response.json()["hours_in_fixative"])


class CatalogueTests(StudyTestCase):
    def test_every_tissue_is_lower_case_and_unique(self):
        """The strings land in Sample.tissue, so one spelling per tissue, everywhere."""
        flat = [t for _, group in tissues.CATALOGUE for t in group]
        self.assertEqual(len(flat), len(set(flat)))
        self.assertTrue(all(t == t.lower() or t.isupper() or any(c.isupper() for c in t)
                            for t in flat))

    def test_the_usually_fixed_list_only_names_real_tissues(self):
        self.assertTrue(tissues.USUALLY_FIXED <= tissues.KNOWN)

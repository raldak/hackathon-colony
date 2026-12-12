"""The ARRIVE draft: what it writes, and — more importantly — what it refuses to write.

The whole claim of this feature is that no sentence in it is invented. So most of these tests are
about absence: a fact the records do not hold must appear in the gap list and nowhere in the prose.
A test suite that only checked the happy sentences would pass just as well on a module that made
things up.
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from colony.models import Membership, Protocol

from addons.experiments import arrive, services
from addons.experiments.models import AssaySession, Experiment, Sample

from .test_studies import StudyTestCase


def text_of(report: dict) -> str:
    """Every sentence the draft would print, as one string."""
    return " ".join(item["text"] for item in report["items"] + report["recommended"])


def gaps_of(report: dict) -> str:
    return " ".join(report["gaps"])


def item(report: dict, number: int) -> dict:
    return next(entry for entry in report["items"] if entry["number"] == number)


class StructureTests(StudyTestCase):
    def test_all_ten_essential_items_are_present_even_when_empty(self):
        report = arrive.report(self.experiment)
        self.assertEqual([entry["number"] for entry in report["items"]], list(range(1, 11)))

    def test_it_says_where_the_words_came_from(self):
        report = arrive.report(self.experiment)
        self.assertIn("ARRIVE 2.0", report["standard"])
        self.assertIn("no language model", report["written_by"].lower())

    def test_the_same_study_gives_the_same_words_twice(self):
        """Deterministic on purpose: a methods section that changes wording on refresh is not a
        record of anything."""
        first = arrive.report(self.experiment)
        second = arrive.report(self.experiment)
        self.assertEqual(text_of(first), text_of(second))
        self.assertEqual(first["gaps"], second["gaps"])


class DesignTests(StudyTestCase):
    def test_groups_are_named_with_their_dose_and_route(self):
        services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-1"))
        design = item(arrive.report(self.experiment), 1)
        self.assertIn("10 mg/kg", design["text"])
        self.assertIn("PO", design["text"])
        self.assertIn("n=1", design["text"])

    def test_a_blinded_study_prints_codes_and_never_the_treatment(self):
        self.experiment.blinded = True
        self.experiment.save()
        self.treated.code = "B"
        self.treated.save()
        services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-1"))
        design = item(arrive.report(self.experiment), 1)
        self.assertIn("B (n=1)", design["text"])
        self.assertNotIn("10 mg/kg", design["text"])

    def test_dosing_in_the_drinking_water_raises_the_cage_as_the_unit(self):
        """Co-housed animals on treated water are not independent, and a reviewer will say so."""
        self.treated.route = "diet"
        self.treated.save()
        report = arrive.report(self.experiment)
        self.assertIn("experimental unit may be the cage", gaps_of(report))

    def test_a_study_with_no_control_group_is_flagged(self):
        self.vehicle.is_control = False
        self.vehicle.save()
        self.assertIn("No group is marked as the control", gaps_of(arrive.report(self.experiment)))


class SampleSizeTests(StudyTestCase):
    def test_the_power_calculation_is_always_asked_for_and_never_invented(self):
        """The app cannot know why a group was six animals. It must not imply that it does."""
        report = arrive.report(self.experiment)
        self.assertIn("No sample-size justification is recorded", gaps_of(report))
        for word in ("power of", "α =", "effect size of"):
            self.assertNotIn(word, text_of(report))

    def test_it_counts_who_is_on_study_now_and_who_left(self):
        kept = services.assign_mouse(self.experiment, self.vehicle, self.mouse("SYN-1"))
        gone = services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-2"))
        services.exclude_mouse(gone, "lost the cannula")
        size = item(arrive.report(self.experiment), 2)
        self.assertIn("1 animal", size["text"])
        self.assertIn("left it", size["text"])
        self.assertTrue(kept.pk)


class ExclusionTests(StudyTestCase):
    def test_every_exclusion_is_named_with_its_date_and_reason(self):
        dropped = services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-9"))
        services.exclude_mouse(dropped, "tumour reached the humane endpoint")
        inclusion = item(arrive.report(self.experiment), 3)
        self.assertIn("SYN-9", inclusion["text"])
        self.assertIn("tumour reached the humane endpoint", inclusion["text"])
        self.assertIn(str(self.today), inclusion["text"])

    def test_no_exclusions_is_stated_rather_than_left_silent(self):
        services.assign_mouse(self.experiment, self.vehicle, self.mouse("SYN-1"))
        self.assertIn("No animal was excluded", item(arrive.report(self.experiment), 3)["text"])

    def test_it_asks_about_data_points_set_aside(self):
        self.assertIn("outliers", gaps_of(arrive.report(self.experiment)))


class RandomisationTests(StudyTestCase):
    def test_an_unrandomised_study_says_so_instead_of_claiming_randomisation(self):
        """The worst possible failure of this module would be writing the word 'randomised' about
        a study where somebody picked the animals by hand."""
        report = arrive.report(self.experiment)
        self.assertEqual(item(report, 4)["text"], "")
        self.assertIn("No randomisation is recorded", gaps_of(report))

    def test_a_seeded_allocation_is_reported_with_its_seed(self):
        self.experiment.randomization_seed = "2026-12-11-abcd"
        self.experiment.randomized_on = timezone.now()
        self.experiment.save()
        randomisation = item(arrive.report(self.experiment), 4)
        self.assertIn("2026-12-11-abcd", randomisation["text"])
        self.assertIn("reproduce the same allocation", randomisation["text"])

    def test_the_stratification_factors_come_from_the_event_log(self):
        from colony.events import emit
        self.experiment.randomization_seed = "seed-1"
        self.experiment.save()
        emit("cohort.built", lab=self.lab,
             payload={"experiment": self.experiment.code, "balance_by": ["sex", "weight"],
                      "animals": 4})
        text = item(arrive.report(self.experiment), 4)["text"]
        self.assertIn("by sex", text)
        self.assertIn("dealing them out of small blocks", text)


class BlindingTests(StudyTestCase):
    def test_an_unblinded_study_is_asked_to_say_so(self):
        self.assertIn("not marked as blinded", gaps_of(arrive.report(self.experiment)))

    def test_a_blinded_study_is_still_asked_who_was_blinded(self):
        self.experiment.blinded = True
        self.experiment.save()
        report = arrive.report(self.experiment)
        self.assertIn("run blinded", item(report, 5)["text"])
        self.assertIn("Who was blinded is not recorded", gaps_of(report))


class OutcomeAndStatisticsTests(StudyTestCase):
    def setUp(self):
        super().setUp()
        self.animal = services.assign_mouse(self.experiment, self.vehicle, self.mouse("SYN-1"))

    def test_measures_are_described_by_the_shape_they_were_recorded_in(self):
        services.record_measurement(self.animal, "body_weight", 24.3)
        services.record_measurement(self.animal, "alt", 42)
        text = item(arrive.report(self.experiment), 6)["text"]
        self.assertIn("Body weight (g), recorded per animal per day", text)
        self.assertIn("ALT (U/L), recorded once per animal", text)

    def test_a_tolerance_test_reports_its_fast_and_its_challenge(self):
        session = AssaySession.objects.create(
            experiment=self.experiment, kind=AssaySession.Kind.GTT, performed_on=self.today,
            fast_hours=6, challenge_dose=2, challenge_units="g/kg", route="ip")
        services.record_measurement(self.animal, "glucose", 110, session=session, minutes=0)
        report = arrive.report(self.experiment)
        self.assertIn("fasted for 6 h", item(report, 9)["text"])
        self.assertIn("2 g/kg ip", item(report, 6)["text"])

    def test_the_statistics_item_states_what_was_computed_and_no_more(self):
        statistics = item(arrive.report(self.experiment), 7)
        self.assertIn("standard error of the mean", statistics["text"])
        for invented in ("t-test", "ANOVA", "p <", "significant"):
            self.assertNotIn(invented, statistics["text"])

    def test_it_asks_for_the_test_and_whether_it_was_chosen_in_advance(self):
        gaps = gaps_of(arrive.report(self.experiment))
        self.assertIn("No statistical test was applied by the app", gaps)
        self.assertIn("before the data were seen", gaps)

    def test_the_auc_rule_is_stated_only_when_a_curve_exists(self):
        self.assertNotIn("trapezoidal", item(arrive.report(self.experiment), 7)["text"])
        session = AssaySession.objects.create(experiment=self.experiment, performed_on=self.today)
        services.record_measurement(self.animal, "glucose", 110, session=session, minutes=0)
        self.assertIn("without baseline correction",
                      item(arrive.report(self.experiment), 7)["text"])

    def test_endpoint_results_are_reported_with_their_n(self):
        for i, value in enumerate((30.0, 40.0)):
            animal = services.assign_mouse(self.experiment, self.treated, self.mouse(f"SYN-T{i}"))
            services.record_measurement(animal, "alt", value)
        results = item(arrive.report(self.experiment), 10)
        self.assertIn("ALT (U/L)", results["text"])
        self.assertIn("n=2", results["text"])


class AnimalTests(StudyTestCase):
    def test_sex_species_and_age_come_from_the_animals_themselves(self):
        services.assign_mouse(self.experiment, self.vehicle, self.mouse("SYN-1", sex="F"))
        services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-2", sex="M"))
        animals = item(arrive.report(self.experiment), 8)
        self.assertIn("1 male and 1 female Mus musculus", animals["text"])
        self.assertIn("days", animals["text"])

    def test_a_missing_strain_is_a_gap_not_a_guess(self):
        services.assign_mouse(self.experiment, self.vehicle, self.mouse("SYN-1"))
        report = arrive.report(self.experiment)
        self.assertIn("No strain is recorded", gaps_of(report))
        self.assertNotIn("C57BL/6", text_of(report))

    def test_an_unknown_date_of_birth_leaves_the_age_unwritten(self):
        mouse = self.mouse("SYN-1")
        mouse.dob = None
        mouse.save()
        services.assign_mouse(self.experiment, self.vehicle, mouse)
        report = arrive.report(self.experiment)
        self.assertIn("no dates of birth are recorded", gaps_of(report).lower())
        self.assertNotIn("Age at the start", text_of(report))

    def test_weights_are_reported_as_a_range_when_they_were_taken(self):
        for i, weight in enumerate((22.0, 26.0)):
            services.assign_mouse(self.experiment, self.vehicle, self.mouse(f"SYN-{i}"),
                                  baseline_weight_g=weight)
        self.assertIn("22.0–26.0 g", item(arrive.report(self.experiment), 8)["text"])


class ProceduresTests(StudyTestCase):
    def test_doses_actually_given_are_counted_with_their_route(self):
        animal = services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-1"))
        services.record_dose(animal, amount=10, units="mg/kg", route="po", volume_ml=0.2)
        procedures = item(arrive.report(self.experiment), 9)
        self.assertIn("1 dose", procedures["text"])
        self.assertIn("PO", procedures["text"])
        self.assertIn("0.20 mL", procedures["text"])

    def test_histology_reports_its_fixative_and_time_in_it(self):
        animal = services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-1"))
        sample = services.collect_sample(
            animal.mouse, "liver", uid="SYN-1-liver", assignment=animal,
            collected_at=timezone.now() - timedelta(days=2),
            preservation=Sample.Preservation.FRESH)
        services.store_sample(sample, self.box(), "A1")
        services.prep_for_histology(sample, into_fixative_at=timezone.now() - timedelta(hours=24))
        procedures = item(arrive.report(self.experiment), 9)
        self.assertIn("histology", procedures["text"])
        self.assertIn("neutral buffered formalin", procedures["text"].lower())

    def test_anaesthesia_and_euthanasia_are_always_asked_for(self):
        gaps = gaps_of(arrive.report(self.experiment))
        self.assertIn("Anaesthesia and analgesia are not recorded", gaps)
        self.assertIn("euthanasia", gaps)

    def box(self):
        from addons.experiments.models import Box, Freezer, Rack
        freezer = Freezer.objects.create(lab=self.lab, name="SYN freezer", temperature_c=-80)
        rack = Rack.objects.create(freezer=freezer, name="R1")
        return Box.objects.create(rack=rack, name="B1", rows=2, columns=2)


class EthicsTests(StudyTestCase):
    def test_no_protocol_is_a_gap_in_the_bluntest_terms(self):
        self.assertIn("No protocol is attached", gaps_of(arrive.report(self.experiment)))

    def test_an_attached_protocol_is_quoted_with_its_dates(self):
        protocol = Protocol.objects.create(
            lab=self.lab, number="SYN-001", title="Synthetic protocol",
            approved_on=self.today - timedelta(days=30),
            expires_on=self.today + timedelta(days=300))
        self.experiment.protocol = protocol
        self.experiment.save()
        ethics = next(e for e in arrive.report(self.experiment)["recommended"]
                      if e["title"] == "Ethical statement")
        self.assertIn("SYN-001", ethics["text"])
        self.assertIn(str(protocol.approved_on), ethics["text"])

    def test_a_protocol_that_expired_before_the_study_started_is_flagged(self):
        protocol = Protocol.objects.create(
            lab=self.lab, number="SYN-OLD", approved_on=self.today - timedelta(days=800),
            expires_on=self.today - timedelta(days=30))
        self.experiment.protocol = protocol
        self.experiment.save()
        self.assertIn("before this study started", gaps_of(arrive.report(self.experiment)))


class ArriveApiTests(StudyTestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user("arrive", password="pw-for-tests")
        Membership.objects.create(lab=self.lab, user=self.user, role="viewer")
        self.client.force_login(self.user)

    def test_a_viewer_can_read_the_draft(self):
        response = self.client.get(
            f"/api/experiments/{self.experiment.pk}/arrive/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(len(body["items"]), 10)
        self.assertTrue(body["gaps"])

    def test_another_lab_cannot_read_it(self):
        from colony.models import Lab
        other = Lab.objects.create(name="Another lab")
        outsider = get_user_model().objects.create_user("outsider-arrive", password="pw-for-tests")
        Membership.objects.create(lab=other, user=outsider, role="member")
        self.client.force_login(outsider)
        response = self.client.get(
            f"/api/experiments/{self.experiment.pk}/arrive/?lab={other.pk}")
        self.assertIn(response.status_code, (403, 404))

    def test_the_draft_is_read_only(self):
        before = Experiment.objects.get(pk=self.experiment.pk).updated_at
        self.client.get(f"/api/experiments/{self.experiment.pk}/arrive/?lab={self.lab.pk}")
        self.assertEqual(Experiment.objects.get(pk=self.experiment.pk).updated_at, before)

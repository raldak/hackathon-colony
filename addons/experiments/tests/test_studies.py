"""Experiments add-on: enrollment, dosing, timepoints, samples, and storage. Synthetic data only."""

from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from colony.models import Cage, Lab, Mouse
from colony import services as colony_services

from addons.experiments import services
from addons.experiments.models import (Assignment, Box, Experiment, Freezer, Group, Rack, Sample,
                                       Timepoint)
from addons.experiments.services import StudyError


class StudyTestCase(TestCase):
    def setUp(self):
        self.lab = Lab.objects.create(name="Synthetic study lab")
        self.cage = Cage.objects.create(lab=self.lab, barcode="SYN-1", opened_on="2026-01-01")
        self.today = timezone.localdate()
        self.experiment = Experiment.objects.create(
            lab=self.lab, code="SYN-PK-1", title="Compound Q single dose PK",
            starts_on=self.today, compound="Compound Q")
        self.vehicle = Group.objects.create(experiment=self.experiment, name="Vehicle",
                                            is_control=True, position=1)
        self.treated = Group.objects.create(experiment=self.experiment, name="10 mg/kg", dose=10,
                                            dose_units="mg/kg", route=Group.Route.PO, position=2)

    def mouse(self, uid="SYN-M1", sex="F", age_days=70):
        return Mouse.objects.create(lab=self.lab, uid=uid, sex=sex, cage=self.cage,
                                    dob=self.today - timedelta(days=age_days))


class EnrollmentTests(StudyTestCase):
    def test_assigning_an_animal_records_it_on_the_timeline(self):
        mouse = self.mouse()
        assignment = services.assign_mouse(self.experiment, self.treated, mouse)
        self.assertEqual(assignment.status, Assignment.Status.ASSIGNED)
        event = mouse.events.get(kind="study.assigned")
        self.assertEqual(event.payload["experiment"], "SYN-PK-1")
        self.assertEqual(event.payload["group"], "10 mg/kg")

    def test_an_animal_cannot_be_on_two_studies_at_once(self):
        mouse = self.mouse()
        services.assign_mouse(self.experiment, self.treated, mouse)
        other = Experiment.objects.create(lab=self.lab, code="SYN-PK-2", title="Another study",
                                          starts_on=self.today)
        other_group = Group.objects.create(experiment=other, name="Vehicle")
        with self.assertRaises(StudyError) as caught:
            services.assign_mouse(other, other_group, mouse)
        self.assertIn("already on study SYN-PK-1", str(caught.exception))

    def test_an_active_breeder_is_refused(self):
        """Pulling a working breeder into a study silently would wreck the colony plan."""
        sire = self.mouse("SYN-SIRE", sex="M", age_days=120)
        dam = self.mouse("SYN-DAM", sex="F", age_days=120)
        colony_services.setup_mating(self.lab, sire=sire, dams=[dam], cage=self.cage,
                                     setup_date=self.today - timedelta(days=10))
        with self.assertRaises(StudyError) as caught:
            services.assign_mouse(self.experiment, self.treated, dam)
        self.assertIn("active breeder", str(caught.exception))

    def test_a_dead_animal_is_refused(self):
        mouse = self.mouse()
        colony_services.record_exit(mouse, status=Mouse.Status.EUTHANIZED, on=self.today,
                                    reason="synthetic test")
        with self.assertRaises(StudyError):
            services.assign_mouse(self.experiment, self.treated, mouse)

    def test_excluded_animals_keep_their_row_with_a_reason(self):
        """A study has to report its dropouts, so exclusion is never a delete."""
        mouse = self.mouse()
        assignment = services.assign_mouse(self.experiment, self.treated, mouse)
        services.exclude_mouse(assignment, "lost more than 20% body weight")
        assignment.refresh_from_db()
        self.assertEqual(assignment.status, Assignment.Status.EXCLUDED)
        self.assertEqual(assignment.exclusion_reason, "lost more than 20% body weight")
        self.assertEqual(assignment.ended_on, self.today)
        self.assertTrue(Assignment.objects.filter(pk=assignment.pk).exists())

    def test_exclusion_needs_a_reason(self):
        assignment = services.assign_mouse(self.experiment, self.treated, self.mouse())
        with self.assertRaises(StudyError):
            services.exclude_mouse(assignment, "   ")

    def test_an_excluded_animal_can_be_re_enrolled(self):
        mouse = self.mouse()
        first = services.assign_mouse(self.experiment, self.treated, mouse)
        services.exclude_mouse(first, "dosing error")
        second = services.assign_mouse(self.experiment, self.vehicle, mouse)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(self.experiment.assignments.count(), 2)


class DosingTests(StudyTestCase):
    def setUp(self):
        super().setUp()
        self.mouse1 = self.mouse()
        self.assignment = services.assign_mouse(self.experiment, self.treated, self.mouse1)
        for label, minutes in (("pre-dose", -30), ("4 h", 240), ("24 h", 1440)):
            Timepoint.objects.create(experiment=self.experiment, label=label,
                                     minutes_after_dose=minutes, terminal=(minutes == 1440))

    def test_a_dose_defaults_to_the_group_plan_and_is_numbered(self):
        dose = services.record_dose(self.assignment, body_weight_g=22.5)
        self.assertEqual(dose.amount, 10)
        self.assertEqual(dose.units, "mg/kg")
        self.assertEqual(dose.route, Group.Route.PO)
        self.assertEqual(dose.sequence, 1)
        self.assertEqual(services.record_dose(self.assignment).sequence, 2)

    def test_a_dose_can_differ_from_the_plan(self):
        """What went in is what the analysis needs, not what was intended."""
        dose = services.record_dose(self.assignment, amount=9.4, body_weight_g=21.0)
        self.assertEqual(dose.amount, 9.4)
        self.assertEqual(self.treated.dose, 10, "the group's plan is unchanged")

    def test_a_dose_cannot_be_recorded_in_the_future(self):
        with self.assertRaises(StudyError):
            services.record_dose(self.assignment, given_at=timezone.now() + timedelta(hours=1))

    def test_an_excluded_animal_cannot_be_dosed(self):
        services.exclude_mouse(self.assignment, "withdrawn")
        with self.assertRaises(StudyError):
            services.record_dose(self.assignment)

    def test_timepoints_follow_the_dose_that_was_actually_given(self):
        """A dose two hours late moves its own collections; nobody recomputes by hand."""
        late = timezone.now() - timedelta(hours=1)
        services.record_dose(self.assignment, given_at=late)
        schedule = {row["label"]: row["due_at"] for row in services.collection_schedule(self.assignment)}
        self.assertEqual(schedule["4 h"], late + timedelta(hours=4))
        self.assertEqual(schedule["24 h"], late + timedelta(hours=24))
        self.assertEqual(schedule["pre-dose"], late - timedelta(minutes=30))

    def test_no_schedule_without_a_dose(self):
        """Showing guessed clock times would be worse than showing none."""
        self.assertEqual(services.collection_schedule(self.assignment), [])


class SampleTests(StudyTestCase):
    def setUp(self):
        super().setUp()
        self.mouse1 = self.mouse()
        self.assignment = services.assign_mouse(self.experiment, self.treated, self.mouse1)
        self.four_hour = Timepoint.objects.create(experiment=self.experiment, label="4 h",
                                                  minutes_after_dose=240)
        freezer = Freezer.objects.create(lab=self.lab, name="SYN -80", temperature_c=-80)
        rack = Rack.objects.create(freezer=freezer, name="Rack 1")
        self.box = Box.objects.create(rack=rack, name="Box A", rows=9, columns=9)

    def collect(self, uid="SYN-S1", **kwargs):
        return services.collect_sample(self.mouse1, "plasma", uid=uid, **kwargs)

    def test_a_sample_traces_back_to_its_dose_and_forward_to_its_position(self):
        """The whole point: mouse -> dose -> timepoint -> square in a box."""
        dosed_at = timezone.now() - timedelta(hours=5)
        dose = services.record_dose(self.assignment, given_at=dosed_at)
        sample = self.collect(assignment=self.assignment, timepoint=self.four_hour,
                              collected_at=dosed_at + timedelta(hours=4, minutes=3))
        services.store_sample(sample, self.box, "B7")
        sample.refresh_from_db()

        self.assertEqual(sample.mouse, self.mouse1)
        self.assertEqual(sample.dose, dose, "the sample knows which dose its timepoint counts from")
        self.assertAlmostEqual(sample.minutes_after_dose(), 243, places=0)
        self.assertEqual(sample.location, f"{self.box} B7")

    def test_one_square_holds_one_sample(self):
        first = self.collect("SYN-S1")
        second = self.collect("SYN-S2")
        services.store_sample(first, self.box, "A1")
        with self.assertRaises(StudyError) as caught:
            services.store_sample(second, self.box, "A1")
        self.assertIn("already holds SYN-S1", str(caught.exception))

    def test_a_position_outside_the_grid_is_refused(self):
        sample = self.collect()
        with self.assertRaises(StudyError):
            services.store_sample(sample, self.box, "Z99")

    def test_using_a_sample_up_frees_its_square(self):
        first = self.collect("SYN-S1")
        services.store_sample(first, self.box, "C3")
        services.use_sample(first, reason="ran the assay")
        first.refresh_from_db()
        self.assertEqual(first.status, Sample.Status.USED_UP)
        self.assertIsNone(first.box)

        second = self.collect("SYN-S2")
        services.store_sample(second, self.box, "C3")        # the square is free again
        self.assertEqual(second.position, "C3")

    def test_sample_ids_are_unique_within_a_lab(self):
        self.collect("SYN-S1")
        with self.assertRaises(StudyError):
            self.collect("SYN-S1")

    def test_a_timepoint_needs_an_assignment(self):
        """A timepoint without a study is meaningless: there is nothing to count from."""
        with self.assertRaises(StudyError):
            self.collect(timepoint=self.four_hour)

    def test_a_sample_cannot_be_collected_in_the_future(self):
        with self.assertRaises(StudyError):
            self.collect(collected_at=timezone.now() + timedelta(hours=1))

    def test_collection_shows_on_the_mouse_timeline(self):
        self.collect()
        self.assertTrue(self.mouse1.events.filter(kind="sample.collected").exists())


class LifecycleTests(StudyTestCase):
    def test_a_study_needs_groups_and_animals_before_it_runs(self):
        empty = Experiment.objects.create(lab=self.lab, code="SYN-EMPTY", title="Nothing yet")
        with self.assertRaises(StudyError) as caught:
            services.start_experiment(empty)
        self.assertIn("no groups", str(caught.exception))

        Group.objects.create(experiment=empty, name="Vehicle")
        with self.assertRaises(StudyError) as caught:
            services.start_experiment(empty)
        self.assertIn("no animals", str(caught.exception))

    def test_starting_and_closing_a_study(self):
        services.assign_mouse(self.experiment, self.treated, self.mouse())
        services.start_experiment(self.experiment)
        self.experiment.refresh_from_db()
        self.assertEqual(self.experiment.status, Experiment.Status.RUNNING)

        services.close_experiment(self.experiment)
        self.experiment.refresh_from_db()
        self.assertEqual(self.experiment.status, Experiment.Status.COMPLETE)
        self.assertEqual(self.experiment.ends_on, self.today)

    def test_closing_a_study_leaves_no_animal_dangling(self):
        """Animals still on study are completed with it, so none sit 'assigned' forever."""
        on_study = services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-A"))
        dropped = services.assign_mouse(self.experiment, self.vehicle, self.mouse("SYN-B"))
        services.exclude_mouse(dropped, "failed inclusion criteria")
        services.start_experiment(self.experiment)
        services.close_experiment(self.experiment)

        on_study.refresh_from_db()
        dropped.refresh_from_db()
        self.assertEqual(on_study.status, Assignment.Status.COMPLETED)
        self.assertEqual(dropped.status, Assignment.Status.EXCLUDED, "an exclusion is not overwritten")
        self.assertFalse(self.experiment.assignments.filter(status=Assignment.Status.ASSIGNED).exists())

    def test_a_closed_study_takes_no_new_animals(self):
        services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-A"))
        services.start_experiment(self.experiment)
        services.close_experiment(self.experiment)
        with self.assertRaises(StudyError):
            services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-C"))

    def test_the_blinded_label_hides_the_group_name(self):
        self.treated.code = "B"
        self.treated.save()
        self.assertEqual(self.treated.label, "10 mg/kg")
        self.experiment.blinded = True
        self.experiment.save()
        self.treated.refresh_from_db()
        self.assertEqual(self.treated.label, "B")

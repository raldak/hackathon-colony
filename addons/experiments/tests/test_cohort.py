"""The cohort builder: eligibility, reproducible randomization, and honest warnings."""

from __future__ import annotations

from datetime import timedelta

from colony.models import Mouse, Observation

from addons.experiments import cohort, services
from addons.experiments.models import Assignment, Experiment, Group

from .test_studies import StudyTestCase


class CandidateTests(StudyTestCase):
    def test_unusable_animals_come_back_with_their_reason(self):
        """Hiding them invites "why isn't my mouse in the list?"; the answer should be on screen."""
        self.mouse("SYN-OK")
        busy = self.mouse("SYN-BUSY")
        other = Experiment.objects.create(lab=self.lab, code="SYN-OTHER", title="Another study",
                                          starts_on=self.today)
        services.assign_mouse(other, Group.objects.create(experiment=other, name="A"), busy)

        found = {c.mouse.uid: c for c in cohort.find_candidates(self.experiment)}
        self.assertTrue(found["SYN-OK"].eligible)
        self.assertFalse(found["SYN-BUSY"].eligible)
        self.assertIn("already on study SYN-OTHER", found["SYN-BUSY"].problems[0])

    def test_animals_that_left_the_colony_are_not_searched(self):
        """A candidate list shouldn't carry every mouse that ever died."""
        self.mouse("SYN-OK")
        dead = self.mouse("SYN-DEAD")
        Mouse.objects.filter(pk=dead.pk).update(status=Mouse.Status.DEAD, exit_date=self.today)
        found = {c.mouse.uid for c in cohort.find_candidates(self.experiment)}
        self.assertEqual(found, {"SYN-OK"})

    def test_age_and_sex_filters(self):
        self.mouse("SYN-YOUNG", sex="F", age_days=10)
        self.mouse("SYN-ADULT", sex="F", age_days=70)
        self.mouse("SYN-MALE", sex="M", age_days=70)

        found = {c.mouse.uid for c in cohort.find_candidates(
            self.experiment, sex="F", min_age_days=42)}
        self.assertEqual(found, {"SYN-ADULT"})

    def test_the_most_recent_weight_is_used(self):
        mouse = self.mouse("SYN-W")
        Observation.objects.create(mouse=mouse, kind=Observation.Kind.WEIGHT, value=20.0,
                                   observed_on=self.today - timedelta(days=7))
        Observation.objects.create(mouse=mouse, kind=Observation.Kind.WEIGHT, value=24.5,
                                   observed_on=self.today)
        candidate = cohort.find_candidates(self.experiment)[0]
        self.assertEqual(candidate.weight_g, 24.5)


class CohortTestCase(StudyTestCase):
    """Shared helpers. Tests live in the subclasses so none of them run twice."""

    def herd(self, n=12, sex_split=True):
        mice = []
        for i in range(n):
            sex = "F" if (not sex_split or i % 2 == 0) else "M"
            mice.append(self.mouse(f"SYN-{i:02d}", sex=sex))
        return mice

    def plan(self, seed="abc", **kwargs):
        candidates = cohort.find_candidates(self.experiment)
        return cohort.plan_cohort(self.experiment, candidates, seed=seed, **kwargs)

    @staticmethod
    def uids(plan):
        return {entry["name"]: [m["uid"] for m in entry["mice"]] for entry in plan["groups"]}


class RandomizationTests(CohortTestCase):
    def test_the_same_seed_gives_the_same_split(self):
        """A split nobody can reproduce is not a randomization."""
        self.herd()
        self.assertEqual(self.uids(self.plan(seed="seed-1")),
                         self.uids(self.plan(seed="seed-1")))

    def test_a_different_seed_gives_a_different_split(self):
        self.herd()
        self.assertNotEqual(self.uids(self.plan(seed="seed-1")),
                            self.uids(self.plan(seed="seed-2")))

    def test_sex_is_balanced_across_groups(self):
        """Without stratifying, one group can end up all male; that's a confound, not bad luck."""
        self.herd(n=12)
        plan = self.plan(balance_by=("sex",))
        for entry in plan["groups"]:
            sexes = [m["sex"] for m in entry["mice"]]
            self.assertEqual(sexes.count("F"), sexes.count("M"),
                             f"{entry['name']} is not sex-balanced: {sexes}")

    def test_weight_blocking_keeps_group_means_close(self):
        mice = self.herd(n=12, sex_split=False)
        for index, mouse in enumerate(mice):          # 18.0 g .. 29.0 g
            Observation.objects.create(mouse=mouse, kind=Observation.Kind.WEIGHT,
                                       value=18.0 + index, observed_on=self.today)
        plan = self.plan(by_weight=True)
        means = [entry["mean_weight_g"] for entry in plan["groups"]]
        self.assertLess(max(means) - min(means), 1.5, f"group means drifted apart: {means}")

    def test_per_group_caps_the_number_taken(self):
        self.herd(n=12)
        plan = self.plan(per_group=3)
        for entry in plan["groups"]:
            self.assertEqual(len(entry["mice"]), 3)
        self.assertEqual(len(plan["not_used"]), 6)

    def test_a_short_cohort_is_flagged_not_hidden(self):
        self.herd(n=3)
        self.vehicle.target_n = 5
        self.vehicle.save()
        plan = self.plan()
        self.assertTrue(any("short" in w for w in plan["warnings"]), plan["warnings"])

    def test_asking_for_more_than_exist_is_flagged(self):
        """Asking for 4 a group and getting 3 must be said out loud, not look deliberate."""
        self.herd(n=6)
        plan = self.plan(per_group=4)
        shortfalls = [w for w in plan["warnings"] if "short" in w]
        self.assertEqual(len(shortfalls), 2, plan["warnings"])
        self.assertIn("3 of 4 wanted", shortfalls[0])

    def test_planning_writes_nothing(self):
        """Assistants and tools propose; a person confirms (CLAUDE.md rule 9)."""
        self.herd(n=4)
        self.plan()
        self.assertEqual(Assignment.objects.count(), 0)


class CommitCohortTests(CohortTestCase):
    def test_committing_assigns_everyone_and_records_the_seed(self):
        self.herd(n=8)
        plan = self.plan(seed="run-7")
        created = cohort.commit_cohort(self.experiment, plan)

        self.assertEqual(len(created), 8)
        self.assertEqual(Assignment.objects.filter(status=Assignment.Status.ASSIGNED).count(), 8)
        self.experiment.refresh_from_db()
        self.assertEqual(self.experiment.randomization_seed, "run-7",
                         "a split nobody can reproduce is not a randomization")
        self.assertIsNotNone(self.experiment.randomized_on)

    def test_the_split_that_was_shown_is_the_split_that_is_written(self):
        self.herd(n=8)
        plan = self.plan(seed="run-7")
        cohort.commit_cohort(self.experiment, plan)
        for entry in plan["groups"]:
            written = set(Assignment.objects.filter(group_id=entry["group"])
                          .values_list("mouse__uid", flat=True))
            self.assertEqual(written, {m["uid"] for m in entry["mice"]})

    def test_committing_without_a_seed_is_refused(self):
        self.herd(n=4)
        plan = self.plan()
        plan["seed"] = ""
        with self.assertRaises(services.StudyError):
            cohort.commit_cohort(self.experiment, plan)

    def test_an_animal_taken_by_another_study_first_stops_the_whole_commit(self):
        """All or nothing: a half-written cohort is worse than a refused one."""
        self.herd(n=4)
        plan = self.plan(seed="run-7")
        stolen_uid = plan["groups"][0]["mice"][0]["uid"]
        other = Experiment.objects.create(lab=self.lab, code="SYN-FAST", title="Got there first",
                                          starts_on=self.today)
        services.assign_mouse(other, Group.objects.create(experiment=other, name="A"),
                              Mouse.objects.get(lab=self.lab, uid=stolen_uid))

        with self.assertRaises(services.StudyError):
            cohort.commit_cohort(self.experiment, plan)
        self.assertEqual(self.experiment.assignments.count(), 0, "nothing was half-written")

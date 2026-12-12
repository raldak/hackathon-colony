"""
Tests for the dashboard figures.

Most of these are about what the overview refuses to do: invent an age for an animal with no
date of birth, clamp a crowded cage to full, use a number the lab did not set, or disagree with
the task list about which cage is in trouble. A dashboard that is confidently wrong is worse
than no dashboard, because people stop checking it.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from colony.models import Cage, Lab, Litter, Mating, Membership, Mouse, Strain, Task
from colony.overview import age_bands, overview
from colony_core.policy import ColonyPolicy


class OverviewTests(APITestCase):
    def setUp(self):
        users = get_user_model()
        self.lab = Lab.objects.create(name="Overview Lab")
        self.other = Lab.objects.create(name="Someone Else's Lab")
        self.member = users.objects.create_user("tech", password="not-a-real-pass-1")
        Membership.objects.create(user=self.member, lab=self.lab, role="member")
        self.today = timezone.localdate()

    def born(self, days_ago):
        return self.today - timedelta(days=days_ago)

    def mouse(self, *, days_ago=100, sex="F", cage=None, strain=None, lab=None,
              status=Mouse.Status.ALIVE):
        return Mouse.objects.create(lab=lab or self.lab, uid=f"M{Mouse.objects.count() + 1:05d}",
                                    sex=sex, dob=None if days_ago is None else self.born(days_ago),
                                    cage=cage, strain=strain, status=status,
                                    exit_date=None if status == Mouse.Status.ALIVE else self.today)

    def cage(self, *, max_occupancy=None, lab=None, status=Cage.Status.ACTIVE):
        return Cage.objects.create(lab=lab or self.lab,
                                   barcode=f"C-{Cage.objects.count() + 1:05d}",
                                   max_occupancy=max_occupancy, status=status,
                                   closed_on=None if status == Cage.Status.ACTIVE else self.today)

    def read(self):
        return overview(self.lab, self.today)

    # ── counts ──────────────────────────────────────────────────────────────

    def test_counts_only_living_animals(self):
        self.mouse()
        self.mouse(status=Mouse.Status.DEAD)
        self.assertEqual(self.read()["totals"]["mice_alive"], 1)

    def test_counts_only_this_lab(self):
        self.mouse()
        self.mouse(lab=self.other)
        self.assertEqual(self.read()["totals"]["mice_alive"], 1)

    def test_age_bands_follow_the_lab_policy(self):
        self.lab.config = {"policy": {"wean_age_days": 24}}
        self.lab.save()
        labels = [band["label"] for band in self.read()["by_age"]]
        self.assertIn("Pre-weaning (under P24)", labels)
        self.assertNotIn("Pre-weaning (under P21)", labels)

    def test_bands_do_not_overlap_or_leave_a_gap(self):
        bands = age_bands(ColonyPolicy())
        for younger, older in zip(bands, bands[1:]):
            self.assertEqual(younger.to_days, older.from_days)
        self.assertEqual(bands[0].from_days, 0)
        self.assertIsNone(bands[-1].to_days)

    def test_an_animal_lands_in_exactly_one_band(self):
        bands = age_bands(ColonyPolicy())
        for age in (0, 20, 21, 41, 42, 239, 240, 900):
            holders = [band.key for band in bands if band.holds(age)]
            self.assertEqual(len(holders), 1, f"P{age} fell into {holders}")

    def test_an_animal_with_no_dob_is_not_guessed_into_a_band(self):
        self.mouse(days_ago=None)
        rows = {row["key"]: row["n"] for row in self.read()["by_age"]}
        self.assertEqual(rows["unknown"], 1)
        self.assertEqual(rows["adult"], 0)

    def test_the_unknown_row_is_absent_when_every_age_is_recorded(self):
        self.mouse(days_ago=100)
        self.assertNotIn("unknown", [row["key"] for row in self.read()["by_age"]])

    def test_bands_split_by_sex_and_the_parts_sum_to_the_whole(self):
        self.mouse(days_ago=100, sex="M")
        self.mouse(days_ago=100, sex="F")
        self.mouse(days_ago=100, sex="U")
        adult = next(row for row in self.read()["by_age"] if row["key"] == "adult")
        self.assertEqual((adult["M"], adult["F"], adult["U"]), (1, 1, 1))
        self.assertEqual(adult["n"], 3)

    def test_every_living_animal_is_counted_once_across_the_bands(self):
        for age in (10, 30, 100, 400, None):
            self.mouse(days_ago=age)
        report = self.read()
        self.assertEqual(sum(row["n"] for row in report["by_age"]), report["totals"]["mice_alive"])

    def test_strains_are_ordered_biggest_first(self):
        big = Strain.objects.create(lab=self.lab, name="Common")
        small = Strain.objects.create(lab=self.lab, name="Rare")
        self.mouse(strain=big)
        self.mouse(strain=big)
        self.mouse(strain=small)
        self.assertEqual([row["label"] for row in self.read()["by_strain"]], ["Common", "Rare"])

    def test_a_missing_strain_is_labelled_not_recorded_rather_than_none(self):
        self.mouse(strain=None)
        self.assertEqual(self.read()["by_strain"][0]["label"], "(not recorded)")

    # ── cages ───────────────────────────────────────────────────────────────

    def test_a_cage_uses_its_own_limit_when_it_has_one(self):
        cage = self.cage(max_occupancy=2)
        self.mouse(cage=cage)
        self.mouse(cage=cage)
        use = self.read()["cages"]
        self.assertEqual(use["places"], 2)
        self.assertEqual(use["at_limit"], 1)

    def test_a_cage_without_a_limit_falls_back_to_lab_policy(self):
        self.cage(max_occupancy=None)
        self.assertEqual(self.read()["cages"]["places"], ColonyPolicy().max_adults_per_cage)

    def test_a_crowded_cage_is_reported_as_over_not_clamped_to_full(self):
        cage = self.cage(max_occupancy=1)
        self.mouse(cage=cage)
        self.mouse(cage=cage)
        use = self.read()["cages"]
        self.assertEqual(use["over_limit"], 1)
        self.assertEqual(use["at_limit"], 0)
        self.assertGreater(use["housed"], use["places"])

    def test_dead_animals_do_not_occupy_a_cage(self):
        cage = self.cage(max_occupancy=5)
        self.mouse(cage=cage, status=Mouse.Status.DEAD)
        use = self.read()["cages"]
        self.assertEqual(use["housed"], 0)
        self.assertEqual(use["empty"], 1)

    def test_closed_cages_are_left_out(self):
        self.cage(status=Cage.Status.CLOSED)
        self.assertEqual(self.read()["cages"]["cages"], 0)

    def test_occupancy_spread_counts_every_active_cage(self):
        for _ in range(3):
            self.cage()
        spread = self.read()["cages"]["occupancy"]
        self.assertEqual(sum(row["n"] for row in spread), 3)

    def test_occupancy_labels_read_as_english(self):
        cage = self.cage()
        self.mouse(cage=cage)
        labels = [row["label"] for row in self.read()["cages"]["occupancy"]]
        self.assertIn("1 animal", labels)
        self.assertNotIn("1 animals", labels)

    # ── weaning ─────────────────────────────────────────────────────────────

    def litter_at(self, age_days):
        cage = self.cage()
        mating = Mating.objects.create(lab=self.lab, cage=cage,
                                       code=f"MT-{Mating.objects.count() + 1:04d}",
                                       setup_date=self.born(age_days + 25))
        return Litter.objects.create(lab=self.lab, mating=mating, birth_date=self.born(age_days),
                                     code=f"L-{Litter.objects.count() + 1:04d}", born_total=5, born_alive=5,
                                     status=Litter.Status.NURSING)

    def test_a_litter_past_weaning_age_is_listed_as_overdue(self):
        self.litter_at(40)
        rows = self.read()["weaning"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["stage"], "overdue")

    def test_a_newborn_litter_is_not_on_the_list(self):
        self.litter_at(2)
        self.assertEqual(self.read()["weaning"], [])

    def test_the_list_is_ordered_by_when_weaning_is_due(self):
        self.litter_at(19)
        self.litter_at(26)
        due = [row["due_on"] for row in self.read()["weaning"]]
        self.assertEqual(due, sorted(due))

    def test_weaning_stage_matches_the_function_the_daily_rules_use(self):
        from colony_core.policy import wean_stage
        self.litter_at(25)
        row = self.read()["weaning"][0]
        self.assertEqual(row["stage"], wean_stage(self.born(25), self.today, ColonyPolicy()))

    def test_a_weaned_litter_leaves_the_list(self):
        litter = self.litter_at(30)
        litter.status = Litter.Status.WEANED
        litter.save()
        self.assertEqual(self.read()["weaning"], [])

    # ── at risk ─────────────────────────────────────────────────────────────

    def flag(self, cage, priority, title, key=None):
        return Task.objects.create(lab=self.lab, cage=cage, rule="test", priority=priority,
                                   key=key or f"k{Task.objects.count() + 1}", title=title)

    def test_a_cage_with_an_urgent_task_is_at_risk(self):
        cage = self.cage()
        self.flag(cage, Task.Priority.URGENT, "Cage is crowded")
        rows = self.read()["at_risk"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cage"], cage.barcode)

    def test_a_low_priority_task_does_not_make_a_cage_at_risk(self):
        self.flag(self.cage(), Task.Priority.LOW, "Cage is empty; close it")
        self.assertEqual(self.read()["at_risk"], [])

    def test_a_cage_with_two_problems_appears_once_with_both(self):
        cage = self.cage()
        self.flag(cage, Task.Priority.HIGH, "Two unweaned litters")
        self.flag(cage, Task.Priority.URGENT, "Over its limit")
        rows = self.read()["at_risk"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]["reasons"]), 2)

    def test_a_cage_takes_the_worst_priority_of_its_problems(self):
        cage = self.cage()
        self.flag(cage, Task.Priority.HIGH, "Two unweaned litters")
        self.flag(cage, Task.Priority.URGENT, "Over its limit")
        self.assertEqual(self.read()["at_risk"][0]["priority"], Task.Priority.URGENT)

    def test_a_resolved_task_stops_putting_a_cage_at_risk(self):
        cage = self.cage()
        task = self.flag(cage, Task.Priority.URGENT, "Over its limit")
        task.status = Task.Status.DONE
        task.save()
        self.assertEqual(self.read()["at_risk"], [])

    def test_at_risk_is_ordered_worst_first(self):
        mild = self.cage()
        bad = self.cage()
        self.flag(mild, Task.Priority.HIGH, "Two unweaned litters")
        self.flag(bad, Task.Priority.URGENT, "Over its limit")
        self.assertEqual([row["cage"] for row in self.read()["at_risk"]], [bad.barcode, mild.barcode])

    # ── the endpoint ────────────────────────────────────────────────────────

    def test_endpoint_needs_a_signed_in_user(self):
        self.assertIn(self.client.get(f"/api/overview/?lab={self.lab.pk}").status_code, (401, 403))

    def test_endpoint_refuses_a_lab_you_are_not_in(self):
        self.client.force_authenticate(self.member)
        self.assertIn(self.client.get(f"/api/overview/?lab={self.other.pk}").status_code, (400, 403, 404))

    def test_endpoint_returns_the_figures(self):
        self.client.force_authenticate(self.member)
        self.mouse()
        response = self.client.get(f"/api/overview/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["totals"]["mice_alive"], 1)
        self.assertEqual(response.data["as_of"], self.today.isoformat())

    def test_reading_the_dashboard_writes_nothing(self):
        mouse = self.mouse()
        before = Mouse.objects.get(pk=mouse.pk).updated_at
        events_before = mouse.lab.events.count() if hasattr(mouse.lab, "events") else 0
        self.read()
        self.assertEqual(Mouse.objects.get(pk=mouse.pk).updated_at, before)
        if hasattr(mouse.lab, "events"):
            self.assertEqual(mouse.lab.events.count(), events_before)

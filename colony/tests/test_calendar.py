"""
Tests for the calendar and for handing work to a person.

The calendar's one real job is not to lie: a date worked out from a policy number has to be
marked as worked out, and the same job must not appear twice in one day because two parts of the
app each had an opinion about it.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from colony import calendar
from colony.models import Cage, Lab, Litter, Mating, Membership, Protocol, Task


class CalendarTests(APITestCase):
    def setUp(self):
        users = get_user_model()
        self.lab = Lab.objects.create(name="Calendar Lab")
        self.other = Lab.objects.create(name="Another Lab")
        self.member = users.objects.create_user("tech", password="not-a-real-pass-1")
        self.mate = users.objects.create_user("colleague", password="not-a-real-pass-1")
        self.outsider = users.objects.create_user("stranger", password="not-a-real-pass-1")
        Membership.objects.create(user=self.member, lab=self.lab, role="member")
        Membership.objects.create(user=self.mate, lab=self.lab, role="member")
        self.today = timezone.localdate()
        self.cage = Cage.objects.create(lab=self.lab, barcode="C-00001")

    def day(self, offset):
        return self.today + timedelta(days=offset)

    def mating(self, *, setup=-40, plug=None, status=Mating.Status.ACTIVE):
        return Mating.objects.create(
            lab=self.lab, cage=self.cage, code=f"MT-{Mating.objects.count() + 1:04d}",
            setup_date=self.day(setup), status=status,
            plug_date=None if plug is None else self.day(plug))

    def litter(self, *, born=-10, status=Litter.Status.NURSING):
        return Litter.objects.create(
            lab=self.lab, mating=self.mating(), code=f"L-{Litter.objects.count() + 1:04d}",
            birth_date=self.day(born), born_total=6, born_alive=6, status=status)

    def read(self, lo=-30, hi=30):
        return calendar.entries(self.lab, self.day(lo), self.day(hi))

    def kinds(self, rows=None):
        return [row["kind"] for row in (rows if rows is not None else self.read())]

    # ── what goes on it ─────────────────────────────────────────────────────

    def test_a_birth_is_on_the_day_it_happened(self):
        litter = self.litter(born=-5)
        birth = next(row for row in self.read() if row["kind"] == "birth")
        self.assertEqual(birth["on"], self.day(-5).isoformat())
        self.assertIn(litter.code, birth["title"])

    def test_a_birth_is_reported_as_fact(self):
        self.litter()
        birth = next(row for row in self.read() if row["kind"] == "birth")
        self.assertEqual(birth["certainty"], "happened")

    def test_a_wean_date_is_reported_as_expected_not_as_fact(self):
        self.litter(born=-10)
        wean = next(row for row in self.read() if row["kind"] == "wean_due")
        self.assertEqual(wean["certainty"], "expected")

    def test_a_wean_entry_says_which_policy_number_produced_it(self):
        self.litter(born=-10)
        wean = next(row for row in self.read() if row["kind"] == "wean_due")
        self.assertIn("P21", wean["detail"])

    def test_a_weaned_litter_has_no_wean_date_left(self):
        self.litter(born=-30, status=Litter.Status.WEANED)
        self.assertNotIn("wean_due", self.kinds())

    def test_an_expected_litter_comes_from_the_plug_date(self):
        self.mating(plug=-5)
        row = next(r for r in self.read() if r["kind"] == "litter_expected")
        self.assertEqual(row["on"], self.day(-5 + 19).isoformat())
        self.assertEqual(row["certainty"], "expected")

    def test_a_mating_with_no_plug_predicts_nothing(self):
        self.mating(plug=None)
        self.assertNotIn("litter_expected", self.kinds())

    def test_an_ended_mating_predicts_nothing(self):
        self.mating(plug=-5, status=Mating.Status.ENDED)
        self.assertNotIn("litter_expected", self.kinds())

    def test_a_protocol_expiry_is_on_the_calendar(self):
        Protocol.objects.create(lab=self.lab, number="IACUC-1", expires_on=self.day(10))
        row = next(r for r in self.read() if r["kind"] == "protocol_expiry")
        self.assertIn("IACUC-1", row["title"])

    def test_an_open_task_with_a_date_is_on_the_calendar(self):
        Task.objects.create(lab=self.lab, rule="genotype", key="g1", title="Genotype litter",
                            due_on=self.day(3))
        self.assertIn("task", self.kinds())

    def test_a_finished_task_is_not(self):
        Task.objects.create(lab=self.lab, rule="genotype", key="g1", title="Genotype litter",
                            due_on=self.day(3), status=Task.Status.DONE)
        self.assertNotIn("task", self.kinds())

    def test_a_wean_appears_once_when_a_task_already_covers_it(self):
        litter = self.litter(born=-10)
        Task.objects.create(lab=self.lab, rule="wean", key=f"wean:{litter.pk}", litter=litter,
                            title=f"Wean litter {litter.code}", due_on=self.day(11))
        rows = self.read()
        self.assertEqual(self.kinds(rows).count("task"), 1)
        self.assertNotIn("wean_due", self.kinds(rows))

    # ── the window ──────────────────────────────────────────────────────────

    def test_nothing_outside_the_window_comes_back(self):
        self.litter(born=-200)
        self.assertEqual(self.read(-30, 30), [])

    def test_entries_come_back_soonest_first(self):
        self.litter(born=-20)
        self.litter(born=-5)
        dates = [row["on"] for row in self.read()]
        self.assertEqual(dates, sorted(dates))

    def test_a_backwards_window_is_refused(self):
        with self.assertRaises(ValueError):
            calendar.entries(self.lab, self.day(10), self.day(1))

    def test_a_window_longer_than_a_year_is_refused(self):
        with self.assertRaises(ValueError):
            calendar.entries(self.lab, self.day(0), self.day(500))

    def test_another_lab_is_never_on_this_calendar(self):
        Protocol.objects.create(lab=self.other, number="THEIRS", expires_on=self.day(5))
        self.assertEqual(self.read(), [])

    # ── what is due now ─────────────────────────────────────────────────────

    def test_due_soon_counts_how_late_something_is(self):
        Task.objects.create(lab=self.lab, rule="wean", key="w1", title="Wean", due_on=self.day(-4))
        row = calendar.due_soon(self.lab, self.today)[0]
        self.assertEqual(row["overdue_days"], 4)

    def test_something_due_today_is_not_called_late(self):
        Task.objects.create(lab=self.lab, rule="wean", key="w1", title="Wean", due_on=self.today)
        self.assertEqual(calendar.due_soon(self.lab, self.today)[0]["overdue_days"], 0)

    def test_due_soon_leaves_out_what_is_weeks_away(self):
        Task.objects.create(lab=self.lab, rule="wean", key="w1", title="Wean", due_on=self.day(20))
        self.assertEqual(calendar.due_soon(self.lab, self.today), [])

    def test_due_soon_leaves_out_a_task_with_no_date(self):
        Task.objects.create(lab=self.lab, rule="empty", key="e1", title="Close the cage")
        self.assertEqual(calendar.due_soon(self.lab, self.today), [])

    def test_due_soon_names_whoever_has_it(self):
        task = Task.objects.create(lab=self.lab, rule="wean", key="w1", title="Wean",
                                   due_on=self.today, assigned_to=self.mate)
        self.assertEqual(calendar.due_soon(self.lab, self.today)[0]["assigned_to"], "colleague")
        self.assertEqual(task.assigned_to, self.mate)

    # ── the endpoint ────────────────────────────────────────────────────────

    def test_endpoint_returns_a_window_and_what_is_due(self):
        self.client.force_authenticate(self.member)
        self.litter(born=-5)
        response = self.client.get(f"/api/calendar/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("entries", response.data)
        self.assertIn("due_soon", response.data)

    def test_endpoint_refuses_a_window_that_is_too_long(self):
        self.client.force_authenticate(self.member)
        response = self.client.get(
            f"/api/calendar/?lab={self.lab.pk}&from={self.day(0)}&to={self.day(500)}")
        self.assertEqual(response.status_code, 400)

    def test_endpoint_needs_a_signed_in_user(self):
        self.assertIn(self.client.get(f"/api/calendar/?lab={self.lab.pk}").status_code, (401, 403))


class AssignTests(APITestCase):
    def setUp(self):
        users = get_user_model()
        self.lab = Lab.objects.create(name="Assign Lab")
        self.member = users.objects.create_user("tech", password="not-a-real-pass-1")
        self.mate = users.objects.create_user("colleague", password="not-a-real-pass-1")
        self.viewer = users.objects.create_user("guest", password="not-a-real-pass-1")
        self.outsider = users.objects.create_user("stranger", password="not-a-real-pass-1")
        Membership.objects.create(user=self.member, lab=self.lab, role="member")
        Membership.objects.create(user=self.mate, lab=self.lab, role="member")
        Membership.objects.create(user=self.viewer, lab=self.lab, role="viewer")
        self.task = Task.objects.create(lab=self.lab, rule="wean", key="w1", title="Wean a litter")

    def assign(self, to, user=None):
        self.client.force_authenticate(user or self.member)
        return self.client.post(f"/api/tasks/{self.task.pk}/assign/?lab={self.lab.pk}",
                                {"to": to}, format="json")

    def test_a_task_can_be_handed_to_a_colleague(self):
        response = self.assign("colleague")
        self.assertEqual(response.status_code, 200, response.content)
        self.task.refresh_from_db()
        self.assertEqual(self.task.assigned_to, self.mate)

    def test_the_task_comes_back_naming_the_person_not_a_row_id(self):
        self.assertEqual(self.assign("colleague").data["assigned_to"], "colleague")

    def test_a_task_can_be_put_back(self):
        self.assign("colleague")
        self.assign(None)
        self.task.refresh_from_db()
        self.assertIsNone(self.task.assigned_to)

    def test_work_cannot_be_given_to_someone_outside_the_workspace(self):
        response = self.assign("stranger")
        self.assertEqual(response.status_code, 400, response.content)
        self.task.refresh_from_db()
        self.assertIsNone(self.task.assigned_to)

    def test_an_unknown_username_is_refused(self):
        self.assertEqual(self.assign("nobody-at-all").status_code, 400)

    def test_a_viewer_cannot_hand_out_work(self):
        response = self.assign("colleague", user=self.viewer)
        self.assertIn(response.status_code, (400, 403))
        self.task.refresh_from_db()
        self.assertIsNone(self.task.assigned_to)

    def test_assigning_leaves_a_trace_in_the_history(self):
        self.assign("colleague")
        self.assertTrue(self.lab.events.filter(kind="task.assigned").exists())

    def test_the_people_list_is_only_this_workspace(self):
        self.client.force_authenticate(self.member)
        response = self.client.get(f"/api/tasks/people/?lab={self.lab.pk}")
        names = sorted(row["username"] for row in response.data)
        self.assertEqual(names, ["colleague", "guest", "tech"])

    def test_tasks_can_be_filtered_to_mine(self):
        self.assign("tech")
        self.client.force_authenticate(self.member)
        response = self.client.get(f"/api/tasks/?lab={self.lab.pk}&assigned_to=me")
        self.assertEqual(len(response.data["results"]), 1)

    def test_tasks_can_be_filtered_to_what_nobody_has_taken(self):
        self.client.force_authenticate(self.member)
        response = self.client.get(f"/api/tasks/?lab={self.lab.pk}&assigned_to=nobody")
        self.assertEqual(len(response.data["results"]), 1)
        self.assign("colleague")
        response = self.client.get(f"/api/tasks/?lab={self.lab.pk}&assigned_to=nobody")
        self.assertEqual(len(response.data["results"]), 0)

"""
Public pages: the parts a person reaches before signing in.

The thing worth testing is the boundary. These endpoints are open, so they must take a report and
nothing else: no colony data out, no way in.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from addons.public_site.models import BugReport
from colony.models import Lab, Membership


class FeedbackTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_anyone_can_report_a_bug_without_an_account(self):
        """Someone stuck on the sign-in page has no account to report with."""
        response = self.client.post("/api/feedback/",
                                    {"summary": "The Lines tab says to pass a lab",
                                     "detail": "Clicked Lines, got an error.", "page": "/lines"},
                                    format="json")
        self.assertEqual(response.status_code, 201, response.content)
        report = BugReport.objects.get()
        self.assertEqual(report.status, BugReport.Status.NEW)
        self.assertIsNone(report.reported_by, "an anonymous report stays anonymous")

    def test_a_signed_in_report_records_who_sent_it(self):
        user = get_user_model().objects.create_user("syn-reporter", password="synthetic-pass-4")
        self.client.force_authenticate(user)
        self.client.post("/api/feedback/", {"summary": "Box grid is hard to read"}, format="json")
        self.assertEqual(BugReport.objects.get().reported_by, user)

    def test_a_report_with_no_summary_is_refused(self):
        response = self.client.post("/api/feedback/", {"detail": "something broke"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(BugReport.objects.count(), 0)

    def test_the_form_cannot_set_status_or_authorship(self):
        """An open endpoint must not let a stranger write fields that are not theirs."""
        other = get_user_model().objects.create_user("syn-other", password="synthetic-pass-5")
        response = self.client.post("/api/feedback/",
                                    {"summary": "Trying it on", "status": "fixed",
                                     "reported_by": other.id, "note": "already handled"},
                                    format="json")
        self.assertEqual(response.status_code, 201)
        report = BugReport.objects.get()
        self.assertEqual(report.status, BugReport.Status.NEW)
        self.assertIsNone(report.reported_by)
        self.assertEqual(report.note, "")

    def test_reports_are_not_readable_over_the_api(self):
        """Reports can name what someone was doing; they are read in the admin, by staff."""
        BugReport.objects.create(summary="Synthetic report")
        self.assertEqual(self.client.get("/api/feedback/").status_code, 405)

    def test_an_open_endpoint_is_no_way_into_colony_data(self):
        lab = Lab.objects.create(name="Synthetic public lab")
        user = get_user_model().objects.create_user("syn-member", password="synthetic-pass-6")
        Membership.objects.create(lab=lab, user=user, role="member")
        for url in ("/api/mice/", "/api/cages/", "/api/experiments/", "/api/samples/"):
            response = self.client.get(url)
            self.assertIn(response.status_code, (401, 403), f"{url} answered a stranger")


class SiteInfoTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    @override_settings(COLONY_SITE={"name": "Synthetic Colony", "institution": "Synthetic Institute",
                                    "contact_name": "", "contact_email": "", "it_help": "",
                                    "ai_policy_url": ""})
    def test_site_info_is_readable_without_signing_in(self):
        response = self.client.get("/api/site-info/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "Synthetic Colony")

    @override_settings(COLONY_SITE={"name": "Colony", "institution": "", "contact_name": "",
                                    "contact_email": "", "it_help": "", "ai_policy_url": ""})
    def test_an_unset_contact_comes_back_empty_rather_than_invented(self):
        self.assertEqual(self.client.get("/api/site-info/").json()["contact_email"], "")

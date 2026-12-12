from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from colony.models import Lab, Locus, Membership, Mouse


class ApiTests(APITestCase):
    def setUp(self):
        users = get_user_model()
        self.lab = Lab.objects.create(name="API Lab")
        self.member = users.objects.create_user("tech", password="not-a-real-pass-1")
        self.viewer = users.objects.create_user("guest", password="not-a-real-pass-1")
        Membership.objects.create(user=self.member, lab=self.lab, role="member")
        Membership.objects.create(user=self.viewer, lab=self.lab, role="viewer")
        self.today = timezone.localdate()

    def day(self, days_ago):
        return (self.today - timedelta(days=days_ago)).isoformat()

    def test_member_runs_breeding_workflow(self):
        self.client.force_authenticate(self.member)
        sire = self.client.post("/api/mice/", {"sex": "M", "dob": self.day(100)}, format="json")
        self.assertEqual(sire.status_code, 201, sire.content)
        dam = self.client.post("/api/mice/", {"sex": "F", "dob": self.day(100)}, format="json")
        mating = self.client.post("/api/matings/", {"sire": sire.data["uid"], "dams": [dam.data["uid"]],
                                                     "setup_date": self.day(40)}, format="json")
        self.assertEqual(mating.status_code, 201, mating.content)
        litter = self.client.post(f"/api/matings/{mating.data['id']}/litters/",
                                  {"birth_date": self.day(21), "born_total": 5}, format="json")
        self.assertEqual(litter.status_code, 201, litter.content)
        pups = self.client.post(f"/api/litters/{litter.data['id']}/wean/", {"males": 2, "females": 3},
                                format="json")
        self.assertEqual(pups.status_code, 201, pups.content)
        self.assertEqual(len(pups.data), 5)

    def test_male_rotates_between_breeding_cages(self):
        self.client.force_authenticate(self.member)
        new = lambda sex: self.client.post("/api/mice/", {"sex": sex, "dob": self.day(100)}, format="json").data["uid"]  # noqa: E731
        stud, dam_a, dam_b = new("M"), new("F"), new("F")
        a = self.client.post("/api/matings/", {"sire": stud, "dams": [dam_a], "setup_date": self.day(40)},
                             format="json")
        b = self.client.post("/api/matings/", {"dams": [dam_b], "setup_date": self.day(40)}, format="json")
        self.assertEqual(b.status_code, 201, b.content)
        self.assertEqual(b.data["current_sires"], [])
        moved = self.client.post(f"/api/matings/{b.data['id']}/add-sire/", {"sire": stud, "on": self.day(30)},
                                 format="json")
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual(moved.data["current_sires"], [stud])
        a_now = self.client.get(f"/api/matings/{a.data['id']}/").data
        self.assertEqual((a_now["status"], a_now["current_sires"], a_now["sires"]), ("active", [], [stud]))
        out = self.client.post(f"/api/matings/{b.data['id']}/remove-sire/", {"on": self.day(1)}, format="json")
        self.assertEqual(out.status_code, 200, out.content)
        self.assertEqual(out.data["current_sires"], [])
        again = self.client.post(f"/api/matings/{b.data['id']}/remove-sire/", {}, format="json")
        self.assertEqual(again.status_code, 400)

    def test_viewer_is_read_only(self):
        self.client.force_authenticate(self.viewer)
        self.assertEqual(self.client.get("/api/mice/").status_code, 200)
        self.assertEqual(self.client.post("/api/mice/", {"sex": "M"}, format="json").status_code, 403)

    def test_workflow_violations_are_400s(self):
        self.client.force_authenticate(self.member)
        uid = self.client.post("/api/mice/", {"sex": "M", "dob": self.day(100)}, format="json").data["uid"]
        response = self.client.post("/api/matings/", {"sire": uid, "dams": [uid]}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("only once", response.data["detail"])

    def test_planner(self):
        Locus.objects.create(lab=self.lab, symbol="Dele1")
        self.client.force_authenticate(self.viewer)
        response = self.client.post("/api/planner/cross/", {
            "loci": ["Dele1"], "sire": {"Dele1": "fl/+"}, "dam": {"Dele1": "fl/+"},
            "target": {"Dele1": "fl/fl"}, "target_sex": "M", "animals_needed": 6}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["p_target"]["fraction"], "1/8")
        self.assertGreater(response.data["litters_needed"], 0)


class PageSizeTests(APITestCase):
    """A print sheet asks for every animal; an attacker asks for a hundred thousand."""

    def setUp(self):
        self.lab = Lab.objects.create(name="Paging lab")
        self.user = get_user_model().objects.create_user("pager", password="pw-for-tests")
        Membership.objects.create(lab=self.lab, user=self.user, role="viewer")
        self.client.force_login(self.user)
        for i in range(12):
            Mouse.objects.create(lab=self.lab, uid=f"PAGE-{i:03d}", sex="F")

    def test_a_bigger_page_can_be_asked_for(self):
        body = self.client.get(f"/api/mice/?lab={self.lab.pk}&page_size=5").json()
        self.assertEqual(len(body["results"]), 5)
        self.assertEqual(body["count"], 12)

    def test_the_page_size_is_capped(self):
        """Without a ceiling this is a way to serialize an entire colony on demand."""
        response = self.client.get(f"/api/mice/?lab={self.lab.pk}&page_size=100000")
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(response.json()["results"]), 1000)

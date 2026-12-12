"""Endpoints the web frontend relies on: session login/logout and the cage-page filters."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from colony import services
from colony.models import Lab, Membership, Task

PASSWORD = "not-a-real-pass-1"


class SessionTests(APITestCase):
    def setUp(self):
        self.lab = Lab.objects.create(name="Session Lab")
        self.user = get_user_model().objects.create_user("tech", password=PASSWORD)
        Membership.objects.create(user=self.user, lab=self.lab, role="member")
        self.csrf_client = APIClient(enforce_csrf_checks=True)
        cache.clear()  # login throttle counts live in the cache
        self.addCleanup(cache.clear)

    def _csrf(self):
        response = self.csrf_client.get("/api/session/")
        self.assertEqual(response.status_code, 200)
        return response.cookies["csrftoken"].value

    def test_anonymous_session_sets_csrf_cookie(self):
        response = self.csrf_client.get("/api/session/")
        self.assertEqual(response.data, {"authenticated": False})
        self.assertIn("csrftoken", response.cookies)

    def test_login_requires_csrf_token(self):
        response = self.csrf_client.post("/api/session/login/", {"username": "tech", "password": PASSWORD},
                                         format="json")
        self.assertEqual(response.status_code, 403)

    def test_login_returns_labs_and_logout_ends_session(self):
        token = self._csrf()
        response = self.csrf_client.post("/api/session/login/", {"username": "tech", "password": PASSWORD},
                                         format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["username"], "tech")
        self.assertEqual(response.data["labs"],
                         [{"id": self.lab.pk, "name": "Session Lab", "role": "member",
                           "species": "mouse", "species_info": self.lab.species_info.as_dict()}])
        # The browser paints the page in this colour, so it has to arrive with the session.
        self.assertTrue(response.data["labs"][0]["species_info"]["colour"])
        self.assertEqual(self.csrf_client.get("/api/tasks/").status_code, 200)

        token = self.csrf_client.cookies["csrftoken"].value  # rotated on login
        self.assertEqual(self.csrf_client.post("/api/session/logout/", HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertEqual(self.csrf_client.get("/api/session/").data, {"authenticated": False})
        self.assertEqual(self.csrf_client.get("/api/tasks/").status_code, 403)

    def test_wrong_password_is_rejected_without_detail(self):
        token = self._csrf()
        response = self.csrf_client.post("/api/session/login/", {"username": "tech", "password": "wrong"},
                                         format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], "Wrong username or password.")

    def test_failed_login_is_logged_without_password(self):
        token = self._csrf()
        with self.assertLogs("colony.auth", level="WARNING") as logs:
            self.csrf_client.post("/api/session/login/", {"username": "tech", "password": "guess-123"},
                                  format="json", HTTP_X_CSRFTOKEN=token)
        self.assertIn("'tech'", logs.output[0])
        self.assertNotIn("guess-123", logs.output[0])

    def test_login_attempts_are_rate_limited(self):
        token = self._csrf()
        codes = [self.csrf_client.post("/api/session/login/", {"username": "tech", "password": "wrong"},
                                       format="json", HTTP_X_CSRFTOKEN=token).status_code for _ in range(11)]
        self.assertEqual(codes[:10], [400] * 10)
        self.assertEqual(codes[10], 429)
        # Even the right password is refused until the window passes.
        right = self.csrf_client.post("/api/session/login/", {"username": "tech", "password": PASSWORD},
                                      format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(right.status_code, 429)

    def test_session_lists_only_own_labs(self):
        Lab.objects.create(name="Other Lab")
        self.client.force_authenticate(self.user)
        self.assertEqual([lab["name"] for lab in self.client.get("/api/session/").data["labs"]], ["Session Lab"])


class CagePageFilterTests(APITestCase):
    def setUp(self):
        self.lab = Lab.objects.create(name="Filter Lab")
        self.other_lab = Lab.objects.create(name="Other Lab")
        self.user = get_user_model().objects.create_user("tech", password=PASSWORD)
        Membership.objects.create(user=self.user, lab=self.lab, role="member")
        self.client.force_authenticate(self.user)
        today = timezone.localdate()
        sire = services.add_mouse(self.lab, sex="M", dob=today - timedelta(days=100))
        dam = services.add_mouse(self.lab, sex="F", dob=today - timedelta(days=100))
        self.mating = services.setup_mating(self.lab, sire=sire, dams=[dam], setup_date=today - timedelta(days=45))
        self.litter = services.record_litter(self.mating, birth_date=today - timedelta(days=22), born_total=6)
        self.cage = self.mating.cage
        services.create_cage(self.lab, barcode="EMPTY-1")
        services.create_cage(self.other_lab, barcode=self.cage.barcode)  # same barcode in another lab

    def test_cage_lookup_by_barcode_is_lab_scoped(self):
        rows = self.client.get("/api/cages/", {"barcode": self.cage.barcode}).data["results"]
        self.assertEqual([row["id"] for row in rows], [self.cage.pk])

    def test_matings_and_litters_filter_by_cage(self):
        matings = self.client.get("/api/matings/", {"cage": self.cage.barcode, "status": "active"}).data
        self.assertEqual([m["id"] for m in matings["results"]], [self.mating.pk])
        litters = self.client.get("/api/litters/", {"cage": self.cage.barcode}).data
        self.assertEqual([lt["id"] for lt in litters["results"]], [self.litter.pk])
        self.assertEqual(self.client.get("/api/litters/", {"cage": "EMPTY-1"}).data["results"], [])

    def test_litter_follows_dam_moved_out_to_deliver(self):
        maternity = services.create_cage(self.lab, barcode="MAT-1")
        services.move_mouse(self.litter.dam or self.mating.members.get(role="dam").mouse, maternity)
        litters = self.client.get("/api/litters/", {"cage": "MAT-1"}).data["results"]
        self.assertEqual([lt["id"] for lt in litters], [self.litter.pk])

    def test_tasks_filter_by_cage_and_carry_barcode(self):
        from colony.rules import run_rules
        run_rules(self.lab)
        tasks = self.client.get("/api/tasks/", {"cage": self.cage.barcode}).data["results"]
        self.assertTrue(tasks)
        self.assertTrue(all(task["cage_barcode"] == self.cage.barcode for task in tasks))


class TaskRefreshTests(APITestCase):
    """Tasks clear right after the workflow that resolves them, not only in the daily run."""

    def setUp(self):
        self.lab = Lab.objects.create(name="Refresh Lab")
        self.user = get_user_model().objects.create_user("tech", password=PASSWORD)
        Membership.objects.create(user=self.user, lab=self.lab, role="member")
        self.client.force_authenticate(self.user)
        today = timezone.localdate()
        sire = services.add_mouse(self.lab, sex="M", dob=today - timedelta(days=100))
        dam = services.add_mouse(self.lab, sex="F", dob=today - timedelta(days=100))
        mating = services.setup_mating(self.lab, sire=sire, dams=[dam], setup_date=today - timedelta(days=45))
        self.litter = services.record_litter(mating, birth_date=today - timedelta(days=22), born_total=4)
        from colony.rules import run_rules
        run_rules(self.lab)

    def wean_tasks(self):
        return Task.objects.filter(lab=self.lab, status="open", litter=self.litter)

    def test_weaning_closes_the_wean_task(self):
        self.assertTrue(self.wean_tasks().exists())
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f"/api/litters/{self.litter.pk}/wean/", {"males": 2, "females": 2},
                                        format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(self.wean_tasks().exists())

    @override_settings(COLONY_REFRESH_TASKS_ON_EVENT=False)
    def test_refresh_can_be_turned_off(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/api/litters/{self.litter.pk}/wean/", {"males": 2, "females": 2}, format="json")
        self.assertTrue(self.wean_tasks().exists())

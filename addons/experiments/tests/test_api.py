"""The experiments API: permissions, the propose-then-confirm flow, and errors people can read."""

from __future__ import annotations

from django.contrib.auth import get_user_model

from colony.models import Lab, Membership, Mouse

from addons.experiments.models import Assignment, Box, Experiment, Freezer, Rack, Sample, Timepoint

from .test_studies import StudyTestCase


class ApiTestCase(StudyTestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user("study-member", password="pw-for-tests")
        Membership.objects.create(lab=self.lab, user=self.user, role="member")
        self.client.force_login(self.user)

    def post(self, path, body=None):
        return self.client.post(path, body or {}, content_type="application/json")


class CohortApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        for i in range(8):
            self.mouse(f"SYN-{i:02d}", sex="F" if i % 2 == 0 else "M")
        self.url = f"/api/experiments/{self.experiment.pk}/"

    def test_candidates_report_who_can_be_used_and_why_not(self):
        response = self.post(self.url + "candidates/", {"lab": self.lab.pk})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["eligible"], 8)
        self.assertTrue(all("problems" in c for c in body["candidates"]))

    def test_planning_needs_a_seed(self):
        """Without one the split can't be reproduced, so it isn't a randomization."""
        response = self.post(self.url + "plan-cohort/", {"lab": self.lab.pk})
        self.assertEqual(response.status_code, 400)
        self.assertIn("seed", response.json()["detail"])

    def test_plan_then_commit(self):
        planned = self.post(self.url + "plan-cohort/",
                            {"lab": self.lab.pk, "seed": "run-1", "per_group": 4})
        self.assertEqual(planned.status_code, 200)
        plan = planned.json()
        self.assertEqual(Assignment.objects.count(), 0, "planning writes nothing")

        committed = self.post(self.url + "commit-cohort/", {**plan, "lab": self.lab.pk})
        self.assertEqual(committed.status_code, 201)
        self.assertEqual(committed.json()["assigned"], 8)
        self.experiment.refresh_from_db()
        self.assertEqual(self.experiment.randomization_seed, "run-1")

    def test_a_viewer_cannot_commit_a_cohort(self):
        viewer = get_user_model().objects.create_user("study-viewer", password="pw-for-tests")
        Membership.objects.create(lab=self.lab, user=viewer, role="viewer")
        plan = self.post(self.url + "plan-cohort/",
                         {"lab": self.lab.pk, "seed": "run-1"}).json()
        self.client.force_login(viewer)
        response = self.post(self.url + "commit-cohort/", {**plan, "lab": self.lab.pk})
        self.assertIn(response.status_code, (403, 400))
        self.assertEqual(Assignment.objects.count(), 0)

    def test_someone_outside_the_lab_sees_nothing(self):
        outsider = get_user_model().objects.create_user("outsider", password="pw-for-tests")
        self.client.force_login(outsider)
        listed = self.client.get("/api/experiments/")
        self.assertEqual(listed.json()["count"], 0)
        self.assertEqual(self.client.get(self.url).status_code, 404)


class StudyDesignApiTests(ApiTestCase):
    def test_adding_and_editing_a_group(self):
        created = self.post("/api/groups/", {
            "lab": self.lab.pk, "experiment": self.experiment.pk, "name": "30 mg/kg",
            "dose": 30, "dose_units": "mg/kg", "route": "po", "target_n": 6})
        self.assertEqual(created.status_code, 201)
        group_id = created.json()["id"]

        edited = self.client.patch(f"/api/groups/{group_id}/?lab={self.lab.pk}",
                                   {"dose": 25}, content_type="application/json")
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.json()["dose"], 25.0)

    def test_a_group_with_animals_cannot_be_deleted(self):
        """Deleting it would take the arm those animals were in with it."""
        from addons.experiments import services

        services.assign_mouse(self.experiment, self.treated, self.mouse("SYN-IN-GROUP"))
        response = self.client.delete(f"/api/groups/{self.treated.pk}/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 400)
        self.assertIn("animals are assigned", response.json()["detail"])

    def test_an_empty_group_can_be_deleted(self):
        response = self.client.delete(f"/api/groups/{self.vehicle.pk}/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 204)

    def test_adding_a_timepoint(self):
        created = self.post("/api/timepoints/", {
            "lab": self.lab.pk, "experiment": self.experiment.pk, "label": "4 h",
            "minutes_after_dose": 240})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(Timepoint.objects.get(pk=created.json()["id"]).experiment,
                         self.experiment)

    def test_a_group_cannot_be_added_to_another_lab_s_study(self):
        other_lab = type(self.lab).objects.create(name="Someone else's lab")
        theirs = Experiment.objects.create(lab=other_lab, code="THEIRS", title="Not mine")
        response = self.post("/api/groups/", {"lab": self.lab.pk, "experiment": theirs.pk,
                                              "name": "Sneaky"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(theirs.groups.count(), 0)


class StorageApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.freezer = Freezer.objects.create(lab=self.lab, name="SYN -80", temperature_c=-80)
        self.rack = Rack.objects.create(freezer=self.freezer, name="R1")
        self.box = Box.objects.create(rack=self.rack, name="Box A", rows=2, columns=3)
        self.animal = self.mouse("SYN-STORE")

    def collect(self, uid):
        response = self.post("/api/samples/collect/", {
            "lab": self.lab.pk, "mouse": self.animal.pk, "tissue": "liver", "uid": uid})
        self.assertEqual(response.status_code, 201)
        return response.json()["id"]

    def test_setting_up_a_freezer_rack_and_box(self):
        freezer = self.post("/api/freezers/", {"lab": self.lab.pk, "name": "SYN -20",
                                               "temperature_c": -20})
        self.assertEqual(freezer.status_code, 201)
        rack = self.post("/api/racks/", {"lab": self.lab.pk, "freezer": freezer.json()["id"],
                                         "name": "Shelf 1"})
        self.assertEqual(rack.status_code, 201)
        box = self.post("/api/boxes/", {"lab": self.lab.pk, "rack": rack.json()["id"],
                                        "name": "Box B", "rows": 9, "columns": 9})
        self.assertEqual(box.status_code, 201)
        self.assertEqual(box.json()["capacity"], 81)

    def test_box_contents_draw_the_whole_grid(self):
        """The screen draws a box as a grid, so every square comes back, filled or not."""
        sample_id = self.collect("SYN-S1")
        self.post(f"/api/samples/{sample_id}/store/",
                  {"lab": self.lab.pk, "box": self.box.pk, "position": "B2"})

        body = self.client.get(f"/api/boxes/{self.box.pk}/contents/?lab={self.lab.pk}").json()
        squares = {s["position"]: s for s in body["squares"]}
        self.assertEqual(len(squares), 6, "2 x 3 grid")
        self.assertEqual(squares["B2"]["uid"], "SYN-S1")
        self.assertEqual(squares["B2"]["mouse_uid"], "SYN-STORE")
        self.assertIsNone(squares["A1"]["sample"])

    def test_a_box_holding_samples_cannot_be_deleted(self):
        sample_id = self.collect("SYN-S1")
        self.post(f"/api/samples/{sample_id}/store/",
                  {"lab": self.lab.pk, "box": self.box.pk, "position": "A1"})
        response = self.client.delete(f"/api/boxes/{self.box.pk}/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 400)
        self.assertIn("still holds samples", response.json()["detail"])

    def test_using_a_sample_up_frees_the_square_for_the_next_one(self):
        first = self.collect("SYN-S1")
        self.post(f"/api/samples/{first}/store/",
                  {"lab": self.lab.pk, "box": self.box.pk, "position": "A1"})
        self.post(f"/api/samples/{first}/use/", {"lab": self.lab.pk, "status": "used_up",
                                                 "reason": "ran the assay"})
        second = self.collect("SYN-S2")
        moved = self.post(f"/api/samples/{second}/store/",
                          {"lab": self.lab.pk, "box": self.box.pk, "position": "A1"})
        self.assertEqual(moved.status_code, 200)

    def test_samples_can_be_filtered_by_what_still_needs_putting_away(self):
        self.collect("SYN-S1")
        stored = self.collect("SYN-S2")
        self.post(f"/api/samples/{stored}/store/",
                  {"lab": self.lab.pk, "box": self.box.pk, "position": "A3"})
        listed = self.client.get(f"/api/samples/?lab={self.lab.pk}&status=stored").json()
        unplaced = [s for s in listed["results"] if s["box"] is None]
        self.assertEqual([s["uid"] for s in unplaced], ["SYN-S1"])


class RunStudyApiTests(ApiTestCase):
    """The demo path: assign, start, dose, see the schedule, collect, store."""

    def setUp(self):
        super().setUp()
        self.animal = self.mouse("SYN-RUN")
        self.four_hour = Timepoint.objects.create(experiment=self.experiment, label="4 h",
                                                  minutes_after_dose=240)
        freezer = Freezer.objects.create(lab=self.lab, name="SYN -80")
        self.box = Box.objects.create(rack=Rack.objects.create(freezer=freezer, name="R1"),
                                      name="Box A")
        assigned = self.post(f"/api/experiments/{self.experiment.pk}/assign/",
                             {"lab": self.lab.pk, "group": self.treated.pk, "mouse": self.animal.pk})
        self.assertEqual(assigned.status_code, 201)
        self.assignment_id = assigned.json()["id"]

    def test_the_whole_run(self):
        started = self.post(f"/api/experiments/{self.experiment.pk}/start/", {"lab": self.lab.pk})
        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.json()["status"], "running")

        dosed = self.post(f"/api/assignments/{self.assignment_id}/dose/",
                          {"lab": self.lab.pk, "body_weight_g": 22.0})
        self.assertEqual(dosed.status_code, 201)
        self.assertEqual(dosed.json()["amount"], 10.0, "the group's planned dose is the default")

        schedule = self.client.get(f"/api/assignments/{self.assignment_id}/schedule/").json()
        self.assertEqual(len(schedule["schedule"]), 1)
        self.assertEqual(schedule["schedule"][0]["label"], "4 h")

        collected = self.post("/api/samples/collect/",
                              {"lab": self.lab.pk, "mouse": self.animal.pk, "tissue": "plasma",
                               "uid": "SYN-S1", "assignment": self.assignment_id,
                               "timepoint": self.four_hour.pk})
        self.assertEqual(collected.status_code, 201)
        sample_id = collected.json()["id"]
        self.assertIsNotNone(collected.json()["minutes_after_dose"],
                             "the sample knows how long after its dose it was taken")

        stored = self.post(f"/api/samples/{sample_id}/store/",
                           {"lab": self.lab.pk, "box": self.box.pk, "position": "B7"})
        self.assertEqual(stored.status_code, 200)
        self.assertEqual(stored.json()["position"], "B7")

    def test_a_broken_rule_comes_back_as_a_readable_message(self):
        self.post(f"/api/assignments/{self.assignment_id}/exclude/",
                  {"lab": self.lab.pk, "reason": "dosing error"})
        response = self.post(f"/api/assignments/{self.assignment_id}/dose/", {"lab": self.lab.pk})
        self.assertEqual(response.status_code, 400)
        self.assertIn("not on study", response.json()["detail"])

    def test_exclusion_needs_a_reason(self):
        response = self.post(f"/api/assignments/{self.assignment_id}/exclude/", {"lab": self.lab.pk})
        self.assertEqual(response.status_code, 400)

    def test_two_samples_cannot_share_a_square(self):
        for uid in ("SYN-S1", "SYN-S2"):
            self.post("/api/samples/collect/",
                      {"lab": self.lab.pk, "mouse": self.animal.pk, "tissue": "liver", "uid": uid})
        first, second = Sample.objects.order_by("pk")
        self.post(f"/api/samples/{first.pk}/store/",
                  {"lab": self.lab.pk, "box": self.box.pk, "position": "A1"})
        clash = self.post(f"/api/samples/{second.pk}/store/",
                          {"lab": self.lab.pk, "box": self.box.pk, "position": "A1"})
        self.assertEqual(clash.status_code, 400)
        self.assertIn("already holds", clash.json()["detail"])


class SharedFreezerTests(ApiTestCase):
    """A -80 is furniture in a room, not the property of one workspace.

    A lab running mice and rats keeps one freezer and puts both species' tubes in it, sometimes in
    the same box. So a freezer has an owner and a list of workspaces it is shared with, and a
    sample from any of them can go into it; each square still says whose sample it is.
    """

    def setUp(self):
        super().setUp()
        self.freezer = Freezer.objects.create(lab=self.lab, name="SYN -80", temperature_c=-80)
        self.rack = Rack.objects.create(freezer=self.freezer, name="R1")
        self.box = Box.objects.create(rack=self.rack, name="Shared box", rows=2, columns=3)

        self.rats = Lab.objects.create(name="SYN rat workspace", species="rat", id_prefix="R")
        Membership.objects.create(lab=self.rats, user=self.user, role="member")
        self.rat = Mouse.objects.create(lab=self.rats, uid="SYN-RAT-1", sex="F")

    def share(self):
        self.freezer.shared_with.add(self.rats)

    def collect_rat_sample(self):
        response = self.post("/api/samples/collect/", {
            "lab": self.rats.pk, "mouse": self.rat.pk, "tissue": "plasma", "uid": "SYN-RAT-S1"})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def test_an_unshared_freezer_is_invisible_to_the_other_workspace(self):
        body = self.client.get(f"/api/freezers/?lab={self.rats.pk}").json()
        self.assertEqual(body["count"], 0)

    def test_sharing_makes_the_freezer_and_its_boxes_visible(self):
        self.share()
        freezers = self.client.get(f"/api/freezers/?lab={self.rats.pk}").json()
        self.assertEqual(freezers["count"], 1)
        shown = freezers["results"][0]
        self.assertEqual(shown["owner_name"], self.lab.name)
        self.assertEqual(shown["shared_with_names"], [self.rats.name])

        boxes = self.client.get(f"/api/boxes/?lab={self.rats.pk}").json()
        self.assertEqual([b["id"] for b in boxes["results"]], [self.box.pk])

    def test_a_rat_sample_cannot_go_into_a_freezer_that_is_not_shared(self):
        sample_id = self.collect_rat_sample()
        response = self.post(f"/api/samples/{sample_id}/store/",
                             {"lab": self.rats.pk, "box": self.box.pk, "position": "A1"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("unknown box", response.json()["detail"])

    def test_two_species_share_one_box_and_each_square_says_which(self):
        self.share()
        rat_sample = self.collect_rat_sample()
        stored = self.post(f"/api/samples/{rat_sample}/store/",
                           {"lab": self.rats.pk, "box": self.box.pk, "position": "A1"})
        self.assertEqual(stored.status_code, 200, stored.content)

        animal = self.mouse("SYN-SHARE")
        mouse_sample = self.post("/api/samples/collect/", {
            "lab": self.lab.pk, "mouse": animal.pk, "tissue": "plasma", "uid": "SYN-MOUSE-S1"})
        self.post(f"/api/samples/{mouse_sample.json()['id']}/store/",
                  {"lab": self.lab.pk, "box": self.box.pk, "position": "A2"})

        squares = {s["position"]: s for s in
                   self.client.get(f"/api/boxes/{self.box.pk}/contents/?lab={self.rats.pk}")
                   .json()["squares"]}
        self.assertEqual(squares["A1"]["species"], "Rat")
        self.assertEqual(squares["A1"]["workspace"], self.rats.name)
        self.assertEqual(squares["A2"]["species"], "Mouse")
        self.assertNotEqual(squares["A1"]["species_colour"], squares["A2"]["species_colour"],
                            "the two species need to be told apart at a glance")

    def test_the_borrowing_workspace_may_read_but_not_rename_the_freezer(self):
        """Sharing lets you store samples, not reorganize someone else's freezer."""
        self.share()
        rat_only = get_user_model().objects.create_user("rat-only", password="pw-for-tests")
        Membership.objects.create(lab=self.rats, user=rat_only, role="member")
        self.client.force_login(rat_only)

        read = self.client.get(f"/api/freezers/{self.freezer.pk}/?lab={self.rats.pk}")
        self.assertEqual(read.status_code, 200, "they have to see it to store anything in it")

        renamed = self.client.patch(f"/api/freezers/{self.freezer.pk}/?lab={self.rats.pk}",
                                    {"name": "mine now"}, content_type="application/json")
        self.assertEqual(renamed.status_code, 403)
        self.freezer.refresh_from_db()
        self.assertEqual(self.freezer.name, "SYN -80")

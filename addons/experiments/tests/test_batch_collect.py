"""
Tests for collection schemas and taking a whole cage at once.

The two properties that matter: every tube traces back to one animal, and a round that cannot be
recorded completely is not recorded at all. A half-written necropsy is worse than none, because
nobody at the bench can tell which half.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from addons.experiments import services
from addons.experiments.models import CollectionSchema, Sample
from colony.models import Cage, Lab, Membership, Mouse


class BatchCollectTests(APITestCase):
    def setUp(self):
        users = get_user_model()
        self.lab = Lab.objects.create(name="Necropsy Lab")
        self.other = Lab.objects.create(name="Another Lab")
        self.member = users.objects.create_user("tech", password="not-a-real-pass-1")
        self.viewer = users.objects.create_user("guest", password="not-a-real-pass-1")
        Membership.objects.create(user=self.member, lab=self.lab, role="member")
        Membership.objects.create(user=self.viewer, lab=self.lab, role="viewer")
        self.cage = Cage.objects.create(lab=self.lab, barcode="C-00001")
        self.mice = [self.mouse(f"SYN-{n:02d}") for n in range(1, 4)]
        self.schema = CollectionSchema.objects.create(
            lab=self.lab, name="Metabolic necropsy",
            items=[{"tissue": "plasma", "preservation": "snap_frozen"},
                   {"tissue": "liver", "preservation": "snap_frozen"}])

    def mouse(self, uid, lab=None):
        return Mouse.objects.create(lab=lab or self.lab, uid=uid, sex="F",
                                    dob=timezone.localdate() - timedelta(days=90),
                                    cage=self.cage if lab is None else None)

    def post(self, body, user=None):
        self.client.force_authenticate(user or self.member)
        return self.client.post(f"/api/samples/collect-batch/?lab={self.lab.pk}", body, format="json")

    # ── sample IDs ──────────────────────────────────────────────────────────

    def test_every_sample_id_names_the_animal_it_came_from(self):
        made = services.collect_batch(self.lab, self.mice, self.schema.items, actor=self.member)
        for sample in made:
            self.assertTrue(sample.uid.startswith(sample.mouse.uid), sample.uid)

    def test_a_second_sample_of_the_same_tissue_gets_its_own_id(self):
        one = services.collect_batch(self.lab, self.mice[:1], [{"tissue": "plasma"}], actor=self.member)
        two = services.collect_batch(self.lab, self.mice[:1], [{"tissue": "plasma"}], actor=self.member)
        self.assertNotEqual(one[0].uid, two[0].uid)
        self.assertEqual(two[0].uid, f"{one[0].uid}-2")

    def test_ids_do_not_collide_inside_one_round(self):
        made = services.collect_batch(self.lab, self.mice, self.schema.items, actor=self.member)
        self.assertEqual(len({sample.uid for sample in made}), len(made))

    def test_a_tissue_with_spaces_becomes_a_readable_id(self):
        made = services.collect_batch(self.lab, self.mice[:1], [{"tissue": "epididymal fat"}],
                                      actor=self.member)
        self.assertEqual(made[0].uid, "SYN-01-epididymal-fat")

    # ── all or nothing ──────────────────────────────────────────────────────

    def test_one_bad_line_writes_nothing_at_all(self):
        with self.assertRaises(services.StudyError):
            services.collect_batch(self.lab, self.mice,
                                   [{"tissue": "liver"}, {"tissue": "  "}], actor=self.member)
        self.assertEqual(Sample.objects.count(), 0)

    def test_an_animal_from_another_lab_stops_the_whole_round(self):
        intruder = self.mouse("OTHER-01", lab=self.other)
        with self.assertRaises(services.StudyError):
            services.collect_batch(self.lab, [*self.mice, intruder], self.schema.items,
                                   actor=self.member)
        self.assertEqual(Sample.objects.count(), 0)

    def test_a_round_with_no_animals_is_refused(self):
        with self.assertRaises(services.StudyError):
            services.collect_batch(self.lab, [], self.schema.items, actor=self.member)

    def test_a_round_with_no_tissues_is_refused(self):
        with self.assertRaises(services.StudyError):
            services.collect_batch(self.lab, self.mice, [], actor=self.member)

    def test_the_round_is_animals_times_tissues(self):
        made = services.collect_batch(self.lab, self.mice, self.schema.items, actor=self.member)
        self.assertEqual(len(made), 3 * 2)

    def test_preservation_comes_from_the_schema(self):
        schema = [{"tissue": "liver", "preservation": "fixed"}]
        made = services.collect_batch(self.lab, self.mice[:1], schema, actor=self.member)
        self.assertEqual(made[0].preservation, "fixed")

    def test_each_sample_records_who_collected_it(self):
        made = services.collect_batch(self.lab, self.mice[:1], self.schema.items, actor=self.member)
        self.assertEqual(made[0].collected_by, self.member)

    # ── the endpoint ────────────────────────────────────────────────────────

    def test_endpoint_collects_a_whole_cage(self):
        response = self.post({"mice": [m.pk for m in self.mice], "schema": self.schema.pk})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(len(response.data), 6)

    def test_endpoint_keeps_the_order_the_rack_was_read_in(self):
        order = [self.mice[2].pk, self.mice[0].pk, self.mice[1].pk]
        response = self.post({"mice": order, "schema": self.schema.pk})
        got = [row["mouse"] for row in response.data]
        self.assertEqual(got[0], order[0])
        self.assertEqual(got[2], order[1])

    def test_endpoint_refuses_an_animal_from_another_workspace(self):
        intruder = self.mouse("OTHER-01", lab=self.other)
        response = self.post({"mice": [self.mice[0].pk, intruder.pk], "schema": self.schema.pk})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Sample.objects.count(), 0)

    def test_endpoint_refuses_a_schema_from_another_workspace(self):
        theirs = CollectionSchema.objects.create(lab=self.other, name="Theirs",
                                                 items=[{"tissue": "liver"}])
        response = self.post({"mice": [self.mice[0].pk], "schema": theirs.pk})
        self.assertEqual(response.status_code, 400)

    def test_endpoint_takes_a_tissue_list_without_a_schema(self):
        response = self.post({"mice": [self.mice[0].pk],
                              "items": [{"tissue": "spleen", "preservation": "rnalater"}]})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data[0]["tissue"], "spleen")

    def test_endpoint_needs_either_a_schema_or_a_list(self):
        self.assertEqual(self.post({"mice": [self.mice[0].pk]}).status_code, 400)

    def test_a_viewer_cannot_collect(self):
        response = self.post({"mice": [self.mice[0].pk], "schema": self.schema.pk}, user=self.viewer)
        self.assertIn(response.status_code, (400, 403))
        self.assertEqual(Sample.objects.count(), 0)

    # ── the schemas themselves ──────────────────────────────────────────────

    def test_a_schema_needs_at_least_one_tissue(self):
        self.client.force_authenticate(self.member)
        response = self.client.post(f"/api/collection-schemas/?lab={self.lab.pk}",
                                    {"name": "Empty", "items": []}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_a_schema_refuses_the_same_tissue_twice_the_same_way(self):
        self.client.force_authenticate(self.member)
        response = self.client.post(
            f"/api/collection-schemas/?lab={self.lab.pk}",
            {"name": "Doubled", "items": [{"tissue": "liver", "preservation": "snap_frozen"},
                                          {"tissue": "Liver", "preservation": "snap_frozen"}]},
            format="json")
        self.assertEqual(response.status_code, 400)

    def test_a_schema_allows_one_tissue_kept_two_ways(self):
        self.client.force_authenticate(self.member)
        response = self.client.post(
            f"/api/collection-schemas/?lab={self.lab.pk}",
            {"name": "Split liver", "items": [{"tissue": "liver", "preservation": "snap_frozen"},
                                              {"tissue": "liver", "preservation": "fixed"}]},
            format="json")
        self.assertEqual(response.status_code, 201, response.content)

    def test_two_schemas_in_one_lab_cannot_share_a_name(self):
        self.client.force_authenticate(self.member)
        response = self.client.post(
            f"/api/collection-schemas/?lab={self.lab.pk}",
            {"name": "Metabolic necropsy", "items": [{"tissue": "liver"}]}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_editing_a_schema_leaves_samples_already_collected_alone(self):
        made = services.collect_batch(self.lab, self.mice[:1], self.schema.items, actor=self.member)
        tissues_before = sorted(sample.tissue for sample in made)
        self.schema.items = [{"tissue": "kidney", "preservation": "fixed"}]
        self.schema.save()
        after = sorted(Sample.objects.values_list("tissue", flat=True))
        self.assertEqual(after, tissues_before)

    def test_a_schema_is_only_visible_in_its_own_workspace(self):
        CollectionSchema.objects.create(lab=self.other, name="Theirs", items=[{"tissue": "liver"}])
        self.client.force_authenticate(self.member)
        response = self.client.get(f"/api/collection-schemas/?lab={self.lab.pk}")
        names = [row["name"] for row in response.data["results"]]
        self.assertEqual(names, ["Metabolic necropsy"])

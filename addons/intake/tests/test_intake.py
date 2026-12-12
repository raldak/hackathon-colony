"""Reading a file or a photograph into a proposal, and applying what a person confirmed.

No test here calls a model or a live site: the vision reader is replaced with a recorded reply.
Every record is synthetic.
"""

from __future__ import annotations

import io
import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from addons.intake import service, vision
from addons.intake.models import Reading
from colony.models import Allele, Cage, Genotype, Lab, Locus, Membership, Mouse

WIDE = ("Sample Code,Dele1,Cre\n"
        "SYN-0001,HOM,POS\n"
        "SYN-0002,HET,NEG\n"
        "SYN-9999,WT,NEG\n")


class IntakeTestCase(TestCase):
    def setUp(self):
        self.lab = Lab.objects.create(name="Synthetic intake lab", id_prefix="SYN")
        self.user = get_user_model().objects.create_user("syn-intake", password="synthetic-pass-1")
        Membership.objects.create(lab=self.lab, user=self.user, role="manager")
        self.client = APIClient()
        self.client.force_login(self.user)

        self.locus = Locus.objects.create(lab=self.lab, symbol="Dele1", label="Dele1")
        Allele.objects.create(locus=self.locus, symbol="+", is_wild_type=True)
        Allele.objects.create(locus=self.locus, symbol="fl")
        # Cre has two non-wild-type alleles on file, so a bare "POS" cannot name one.
        self.cre = Locus.objects.create(lab=self.lab, symbol="Cre", label="Cre")
        Allele.objects.create(locus=self.cre, symbol="0", is_wild_type=True)
        Allele.objects.create(locus=self.cre, symbol="Tg")

        self.cage = Cage.objects.create(lab=self.lab, barcode="SYN-C1")
        self.one = Mouse.objects.create(lab=self.lab, uid="SYN-0001", sex="F", cage=self.cage)
        self.two = Mouse.objects.create(lab=self.lab, uid="SYN-0002", sex="M", cage=self.cage)

    def upload(self, path, name, content, **extra):
        handle = io.BytesIO(content if isinstance(content, bytes) else content.encode())
        handle.name = name
        return self.client.post(path, {"lab": self.lab.pk, "file": handle, **extra},
                                format="multipart")


class GenotypeFileTests(IntakeTestCase):
    def read(self):
        response = self.upload("/api/readings/genotype-file/", "results.csv", WIDE)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_reading_a_file_writes_nothing_to_the_colony(self):
        self.read()
        self.assertEqual(Genotype.objects.count(), 0,
                         "a reading is a proposal; nothing is recorded until someone confirms it")

    def test_a_clear_result_is_suggested_from_the_labs_own_alleles(self):
        rows = {(r["animal"], r["assay"]): r for r in self.read()["proposal"]["rows"]}
        self.assertEqual(rows[("SYN-0001", "Dele1")]["value"], "fl/fl")
        self.assertEqual(rows[("SYN-0002", "Dele1")]["value"], "fl/+")
        self.assertTrue(rows[("SYN-0001", "Dele1")]["include"])

    def test_a_positive_call_with_two_mutant_alleles_suggests_nothing(self):
        """"POS" says the allele is there, not how many copies. Guessing would invent a result."""
        rows = {(r["animal"], r["assay"]): r for r in self.read()["proposal"]["rows"]}
        row = rows[("SYN-0001", "Cre")]
        self.assertEqual(row["value"], "")
        self.assertFalse(row["include"])
        self.assertIn("copies", row["why"])

    def test_an_unknown_animal_is_flagged_rather_than_skipped(self):
        rows = {(r["animal"], r["assay"]): r for r in self.read()["proposal"]["rows"]}
        row = rows[("SYN-9999", "Dele1")]
        self.assertIsNone(row["mouse"])
        self.assertFalse(row["include"])
        self.assertIn("SYN-9999", row["problems"][0])

    def test_applying_records_the_values_the_person_sent_back(self):
        reading = self.read()
        response = self.client.post(
            f"/api/readings/{reading['id']}/apply/?lab={self.lab.pk}",
            {"rows": [{"mouse": self.one.pk, "locus": self.locus.pk, "value": "fl/fl",
                       "animal": "SYN-0001"},
                      {"mouse": self.two.pk, "locus": self.locus.pk, "value": "fl/+",
                       "animal": "SYN-0002"}]}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(response.json()["result"]["recorded"]), 2)
        self.assertEqual(self.one.genotypes.get().value, "fl/fl")
        self.assertEqual(self.one.genotypes.get().status, Genotype.Status.CONFIRMED)

    def test_applying_uses_the_edited_value_not_the_suggestion(self):
        """The screen is where the call is made, so the proposal is not consulted when applying."""
        reading = self.read()
        self.client.post(f"/api/readings/{reading['id']}/apply/?lab={self.lab.pk}",
                         {"rows": [{"mouse": self.one.pk, "locus": self.locus.pk, "value": "fl/+"}]},
                         format="json")
        self.assertEqual(self.one.genotypes.get().value, "fl/+")

    def test_a_genotype_the_locus_does_not_allow_is_reported_not_recorded(self):
        reading = self.read()
        response = self.client.post(
            f"/api/readings/{reading['id']}/apply/?lab={self.lab.pk}",
            {"rows": [{"mouse": self.one.pk, "locus": self.locus.pk, "value": "zz/zz"}]},
            format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["recorded"], [])
        self.assertIn("zz", response.json()["result"]["skipped"][0]["why"])
        self.assertEqual(Genotype.objects.count(), 0)

    def test_a_reading_can_only_be_applied_once(self):
        reading = self.read()
        body = {"rows": [{"mouse": self.one.pk, "locus": self.locus.pk, "value": "fl/fl"}]}
        self.client.post(f"/api/readings/{reading['id']}/apply/?lab={self.lab.pk}", body,
                         format="json")
        again = self.client.post(f"/api/readings/{reading['id']}/apply/?lab={self.lab.pk}", body,
                                 format="json")
        self.assertEqual(again.status_code, 400)
        self.assertIn("already", again.json()["detail"])

    def test_someone_from_another_lab_cannot_see_the_reading(self):
        reading = self.read()
        other = Lab.objects.create(name="Someone else's lab")
        stranger = get_user_model().objects.create_user("syn-stranger", password="synthetic-pass-2")
        Membership.objects.create(lab=other, user=stranger, role="manager")
        client = APIClient()
        client.force_login(stranger)
        self.assertEqual(client.get(f"/api/readings/{reading['id']}/?lab={other.pk}").status_code,
                         404)


CARD = {
    "cage_barcode": "SYN-C2",
    "protocol": "SYN-00-000",
    "line": "Dele1 fl",
    "kind": "holding",
    "animals": [
        {"id": "SYN-0001", "sex": "F", "read_from": "SYN-0001  F", "confidence": "high"},
        {"id": "SYN-0002", "sex": "M", "read_from": "SYN-0002  M", "confidence": "high"},
        {"id": "SYN-7777", "sex": "F", "read_from": "SYN-7??7", "confidence": "low"},
    ],
    "unreadable": ["the date in the corner is smudged"],
}
JPEG = b"\xff\xd8\xff\xe0" + b"synthetic bytes, never sent anywhere in tests"


class CageCardTests(IntakeTestCase):
    def read(self, card=None):
        with mock.patch.object(vision, "read_cage_card", return_value=card or CARD):
            response = self.upload("/api/readings/cage-card/", "card.jpg", JPEG)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_the_photograph_is_not_kept(self):
        reading = Reading.objects.get(pk=self.read()["id"])
        stored = json.dumps(reading.proposal)
        self.assertNotIn("synthetic bytes", stored)
        self.assertEqual([f.name for f in Reading._meta.get_fields() if f.get_internal_type()
                          in {"FileField", "ImageField", "BinaryField"}], [],
                         "a photo of a bench is not something this app should hold on to")

    def test_animals_on_file_are_matched_and_an_unknown_tag_is_flagged(self):
        animals = {a["id"]: a for a in self.read()["proposal"]["animals"]}
        self.assertEqual(animals["SYN-0001"]["mouse"], self.one.pk)
        self.assertIsNone(animals["SYN-7777"]["mouse"])
        self.assertFalse(animals["SYN-7777"]["include"])
        self.assertIn("SYN-7777", animals["SYN-7777"]["problems"][0])

    def test_a_low_confidence_line_is_never_pre_ticked(self):
        card = {**CARD, "animals": [{"id": "SYN-0001", "sex": "F", "read_from": "SYN-000?",
                                     "confidence": "low"}]}
        animal = self.read(card)["proposal"]["animals"][0]
        self.assertFalse(animal["include"])
        self.assertIn("hard to read", " ".join(animal["problems"]))

    def test_a_cage_that_does_not_exist_yet_is_called_out(self):
        proposal = self.read()["proposal"]
        self.assertFalse(proposal["cage_exists"])
        self.assertIn("would open it", " ".join(proposal["notes"]))

    def test_applying_opens_the_cage_and_moves_the_ticked_animals(self):
        reading = self.read()
        response = self.client.post(
            f"/api/readings/{reading['id']}/apply/?lab={self.lab.pk}",
            {"cage_barcode": "SYN-C2", "kind": "holding",
             "animals": [{"mouse": self.one.pk, "id": "SYN-0001"}]}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        result = response.json()["result"]
        self.assertTrue(result["opened"])
        self.assertEqual(result["moved"], [{"animal": "SYN-0001", "to": "SYN-C2"}])
        self.one.refresh_from_db()
        self.assertEqual(self.one.cage.barcode, "SYN-C2")
        self.two.refresh_from_db()
        self.assertEqual(self.two.cage.barcode, "SYN-C1", "an unticked animal is left where it is")

    def test_applying_a_card_does_not_write_sex_or_genotype(self):
        """A card is a record of where animals are. What they are comes from the assay."""
        card = {**CARD, "animals": [{"id": "SYN-0001", "sex": "M", "genotype": "fl/fl",
                                     "read_from": "SYN-0001 M fl/fl", "confidence": "high"}]}
        reading = self.read(card)
        self.client.post(f"/api/readings/{reading['id']}/apply/?lab={self.lab.pk}",
                         {"cage_barcode": "SYN-C2",
                          "animals": [{"mouse": self.one.pk, "id": "SYN-0001"}]}, format="json")
        self.one.refresh_from_db()
        self.assertEqual(self.one.sex, "F", "the card said M; the record is not overwritten")
        self.assertEqual(self.one.genotypes.count(), 0)

    def test_it_will_not_apply_without_a_cage_number(self):
        reading = self.read({**CARD, "cage_barcode": ""})
        response = self.client.post(f"/api/readings/{reading['id']}/apply/?lab={self.lab.pk}",
                                    {"cage_barcode": "", "animals": []}, format="json")
        self.assertEqual(response.status_code, 400)


GEL = {
    "lanes": [
        {"lane": 1, "role": "ladder", "bands": [], "confidence": "high"},
        {"lane": 2, "role": "sample", "bands": [{"position": "upper", "intensity": "strong"}],
         "confidence": "high"},
        {"lane": 3, "role": "sample", "bands": [{"position": "smear", "intensity": "faint"}],
         "confidence": "low", "problem": "the lane is smeared"},
    ],
    "ladder_lane": 1,
    "overall": "A synthetic gel.",
    "unreadable": [],
}


class GelPhotoTests(IntakeTestCase):
    def read(self, **extra):
        with mock.patch.object(vision, "read_gel", return_value=GEL):
            response = self.upload("/api/readings/gel-photo/", "gel.jpg", JPEG, **extra)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_a_gel_never_proposes_a_genotype(self):
        """Which band means which allele is decided by whoever ran it, not by reading the picture."""
        rows = self.read(locus=self.locus.pk,
                         lane_labels=json.dumps({"2": "SYN-0001"}))["proposal"]["rows"]
        self.assertTrue(all(row["value"] == "" for row in rows))
        self.assertTrue(all(row["include"] is False for row in rows))

    def test_lane_labels_come_from_the_person_and_are_matched(self):
        rows = {r["lane"]: r for r in
                self.read(lane_labels=json.dumps({"2": "SYN-0001"}))["proposal"]["rows"]}
        self.assertEqual(rows[2]["mouse"], self.one.pk)
        self.assertEqual(rows[2]["mouse_uid"], "SYN-0001")

    def test_an_unlabelled_sample_lane_says_so(self):
        rows = {r["lane"]: r for r in self.read()["proposal"]["rows"]}
        self.assertIn("No animal named", rows[2]["problems"][0])
        self.assertEqual(rows[1]["problems"], [], "a ladder needs no animal")

    def test_a_hard_to_read_lane_carries_the_reason(self):
        rows = {r["lane"]: r for r in self.read()["proposal"]["rows"]}
        self.assertIn("smeared", " ".join(rows[3]["problems"]))

    def test_the_bands_that_were_seen_are_kept_for_checking(self):
        rows = {r["lane"]: r for r in self.read()["proposal"]["rows"]}
        self.assertEqual(rows[2]["bands"], [{"position": "upper", "intensity": "strong"}])


class SuggestionTests(IntakeTestCase):
    """suggest_genotype only speaks when the lab's own allele list leaves one answer."""

    def test_it_declines_when_a_locus_has_two_mutant_alleles(self):
        Allele.objects.create(locus=self.locus, symbol="del")
        value, why = service.suggest_genotype(self.locus, "two copies")
        self.assertEqual(value, "")
        self.assertIn("does not say which one", why)

    def test_a_failed_assay_suggests_nothing(self):
        self.assertEqual(service.suggest_genotype(self.locus, "no call")[0], "")

    def test_an_unknown_word_suggests_nothing(self):
        value, why = service.suggest_genotype(self.locus, None)
        self.assertEqual(value, "")
        self.assertIn("not one this reader knows", why)


class CardMovesTests(CageCardTests):
    """Applying a card moves animals. Say so before it happens, not after."""

    def test_an_animal_in_another_cage_is_flagged_even_when_the_card_names_a_new_cage(self):
        animals = {a["id"]: a for a in self.read()["proposal"]["animals"]}
        row = animals["SYN-0001"]
        self.assertFalse(row["include"], "nothing that moves an animal is ticked for you")
        self.assertIn("would move it", " ".join(row["problems"]))
        self.assertEqual(row["current_cage"], "SYN-C1")

    def test_an_animal_already_in_that_cage_needs_no_warning(self):
        card = {**CARD, "cage_barcode": "SYN-C1",
                "animals": [{"id": "SYN-0001", "sex": "F", "read_from": "SYN-0001 F",
                             "confidence": "high"}]}
        row = self.read(card)["proposal"]["animals"][0]
        self.assertEqual(row["problems"], [])
        self.assertTrue(row["include"])


class GelControlLaneTests(GelPhotoTests):
    """A lane of water is a lane with no animal in it, not a lost animal."""

    def test_water_is_recognised_as_a_control(self):
        rows = {r["lane"]: r for r in
                self.read(lane_labels=json.dumps({"2": "water", "3": "NTC"}))["proposal"]["rows"]}
        self.assertEqual(rows[2]["role"], "negative_control")
        self.assertEqual(rows[2]["problems"], [])
        self.assertEqual(rows[3]["role"], "negative_control")

    def test_a_real_animal_id_is_still_looked_up(self):
        rows = {r["lane"]: r for r in
                self.read(lane_labels=json.dumps({"2": "SYN-0001"}))["proposal"]["rows"]}
        self.assertEqual(rows[2]["role"], "sample")
        self.assertEqual(rows[2]["mouse"], self.one.pk)

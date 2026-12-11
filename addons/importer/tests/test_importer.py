"""Importer tests on a synthetic workbook shaped like a real lab's genotyping log.

No real colony records: every ID, date, and name below is made up.
"""

import io
import zipfile
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from openpyxl import Workbook
from rest_framework.test import APITestCase

from addons.importer.analyze import (PENDING, Context, analyze, infer_locus_kind, parse_genotype_text,
                                     propose_genotype)
from addons.importer.models import ImportBatch
from addons.importer.reader import read_workbook
from colony import services
from colony.models import Cage, Event, Genotype, Lab, Litter, Mating, Membership, Mouse

TODAY = timezone.localdate()


def d(days_ago: int) -> date:
    return TODAY - timedelta(days=days_ago)


HEADER = ["Project\n(auto)", "Cage #", "Mouse ID\n(Ear Tag)", "Sex", "DOB", "MOM ID", "MOM Genotype\n(auto)",
          "DAD ID", "DAD Genotype\n(auto)", "Geneα\nGenotype", "Tcre\nGenotype", "Age\n(days)", "Status",
          "Event Date\n(euthanasia/breeding)", "Breeding\nCage #", "Notes", "Cage # full\n(hidden, for lookups)"]


def mouse_row(project, cage, uid, sex, dob, mom, dad, gene, cre, status="", event=None, breeding="", notes="",
              cage_full=None):
    return [project, cage, uid, sex, dob, mom, "Genea (fl/+)", dad, "", gene, cre, 50, status, event, breeding,
            notes, cage_full if cage_full is not None else cage]


def build_workbook(extra_rows=(), comparison=True, cage_full_column=True, extra_pairs=()) -> bytes:
    wb = Workbook()
    log = wb.active
    log.title = "Genotyping Log"
    log.append(["Genotyping Log — synthetic"])
    log.append(["Instructions row"])
    log.append([])
    header = HEADER if cage_full_column else HEADER[:-1]
    log.append(header)
    rows = [
        # founders' offspring: mother F1 (not listed -> founder), father placeholder
        mouse_row("P1", "A", 101, "F", d(120), "F1", "Mouse 9", "fl/+", "Cre+", "Breeding", None, "BP-1"),
        mouse_row("P1", None, 102, "M", d(120), "F1", "Mouse 9", "+/+", "Cre-", "Euthanized", d(30), cage_full="A"),
        mouse_row("P1", "B", 103, "M", d(120), "F1", "Mouse 9", "fl/+", "Cre-", "Breeding", None, "BP-1"),
        # offspring of the 101 x 103 pair
        mouse_row("P1", "C", 201, "F", d(40), 101, 103, "fl/fl", "Cre+"),
        mouse_row("P1", None, 202, "F", d(40), 101, 103, "fail", "Cre-", cage_full="C"),
        mouse_row("P1", None, 203, "M", d(40), 101, 103, "Retail", "Cre-", "lost tag", cage_full="C"),
        # duplicate entry of 204 (moved), and a "Transferred" that the notes say is a cage move
        mouse_row("P1", "D", 204, "M", d(40), 101, 103, "fl/+", "NA", "Transferred", d(10), notes="moved to cage E"),
        mouse_row("P1", "E (D+E)", 204, "M", d(40), 101, 103, "fl/+", "NA", "Transferred", d(9),
                  notes="moved to cage E"),
        # euthanized without a date: must be fixed or skipped
        mouse_row("", "F", 205, "F", d(40), "WT", "Mouse 9", "+/+", "unknown", "Euthanized"),
        *extra_rows,
    ]
    for row in rows:
        log.append(row if cage_full_column else row[:-1])

    if comparison:
        active = wb.create_sheet("Genotyping Log- active cages")
        for _ in range(3):
            active.append([])
        active.append(HEADER)
        active.append(mouse_row("P1", "C", 201, "F", d(40), 101, 103, "fl/+", "Cre+"))  # disagrees on Geneα

    pairs = wb.create_sheet("Breeding Pair Cages")
    pairs.append(["Breeding Pair Cages"])
    pairs.append([])
    pairs.append(["P1   —   1 pair"])
    pairs.append(["Project", "Breeding\nCage #", "MOM ID", "MOM Genotype(Geneα;Tcre)\n(auto)", "DAD ID",
                  "DAD Genotype\n(auto)", "Date\nPaired", "Has\nPups?", "Pups\nDOB", "# Pups\nBorn",
                  "Date\nWeaned", "# Pups\nWeaned", "# Males\n(weaned)", "# Females\n(weaned)", "Notes"])
    pairs.append(["P1", "BP-1", 101, "fl/+; Cre+", 103, "fl/+; Cre-", d(65), "Yes", d(40), 6, d(19), None,
                  "2 (M)", "4 (F)", None])
    for extra in extra_pairs:
        pairs.append(extra)
    pairs.append([])
    pairs.append(["Placeholders   —   1 pair"])
    pairs.append(["Project", "Breeding\nCage #", "MOM ID", "MOM Genotype\n(auto)", "DAD ID", "DAD Genotype\n(auto)",
                  "Date\nPaired"])
    pairs.append(["", "BP-2", "WT", "", "Mouse 9", "", "-"])
    wb.create_sheet("README").append(["Notes about the workbook"])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def ctx(**kw):
    policy = dict(max_adults_per_cage=5, gestation_days=19, min_breeding_age_days=42, wean_age_days=21)
    return Context(today=TODAY, **{**policy, **kw})


class ReaderTests(TestCase):
    def test_finds_sheets_columns_and_fills_merged_cages(self):
        parsed = read_workbook(build_workbook(), "colony.xlsx")
        kinds = {s["name"]: s["kind"] for s in parsed["sheets"]}
        self.assertEqual(kinds, {"Genotyping Log": "mice", "Genotyping Log- active cages": "mice",
                                 "Breeding Pair Cages": "pairs", "README": None})
        log = next(s for s in parsed["sheets"] if s["name"] == "Genotyping Log")
        self.assertEqual(log["loci"], ["Geneα", "Tcre"])
        first = log["rows"][0]
        self.assertEqual((first["uid"], first["sex"], first["dob"]), ("101", "F", d(120).isoformat()))
        euthanized = next(r for r in log["rows"] if r["uid"] == "102")
        self.assertEqual(euthanized["event_date"], d(30).isoformat())  # "Event Date (euthanasia/breeding)"
        self.assertEqual(euthanized["cage"], "A")                      # from the helper column
        pairs = next(s for s in parsed["sheets"] if s["kind"] == "pairs")
        self.assertEqual([(p["breeding_cage"], p["project"]) for p in pairs["rows"]],
                         [("BP-1", "P1"), ("BP-2", "Placeholders")])

    def test_fills_merged_cage_down_without_helper_column(self):
        parsed = read_workbook(build_workbook(cage_full_column=False), "colony.xlsx")
        log = next(s for s in parsed["sheets"] if s["name"] == "Genotyping Log")
        row = next(r for r in log["rows"] if r["uid"] == "202")
        self.assertEqual((row["cage"], row["cage_inferred"]), ("C", True))

    def test_csv(self):
        text = "Mouse ID,Sex,DOB,Mom ID,Dad ID,Status\nX1,F,2026-01-02,,,\n"
        parsed = read_workbook(text.encode(), "mice.csv")
        self.assertEqual(parsed["sheets"][0]["rows"][0]["uid"], "X1")


class AnalyzeTests(TestCase):
    def setUp(self):
        self.parsed = read_workbook(build_workbook(), "colony.xlsx")

    def run_it(self, settings=None, decisions=None, **kw):
        return analyze(self.parsed, settings or {}, decisions or {}, ctx(**kw))

    def mouse(self, result, uid):
        return next(m for m in result["mice"] if m["uid"] == uid)

    def codes(self, result, uid):
        return {i["code"] for i in self.mouse(result, uid)["issues"]}

    def test_primary_sheet_and_comparison(self):
        result = self.run_it()
        roles = {s["name"]: s["role"] for s in result["sheets"]}
        self.assertEqual(roles["Genotyping Log"], "primary")
        self.assertEqual(roles["Genotyping Log- active cages"], "comparison")
        self.assertIn("other_sheet_differs", self.codes(result, "201"))

    def test_value_meanings(self):
        result = self.run_it()
        by_key = {m["key"]: m for m in result["mappings"]}
        self.assertEqual(by_key["locus:Tcre|cre+"]["value"], "Tg/?")          # copy number unknown
        self.assertEqual(by_key["locus:Tcre|cre+"]["level"], "confirm")
        self.assertEqual(by_key["locus:Tcre|cre-"]["value"], "0/0")
        self.assertEqual(by_key["locus:Geneα|fail"]["value"], PENDING)
        self.assertEqual(by_key["status|transferred"]["value"], "moved")       # notes say "moved to cage"
        self.assertEqual(by_key["status|transferred"]["level"], "confirm")
        self.assertEqual(by_key["parent|mouse 9"]["value"], "link")            # an untagged animal by name
        self.assertEqual(by_key["parent|mouse 9"]["level"], "confirm")
        self.assertEqual(by_key["parent|wt"]["value"], "wt_untagged")
        self.assertEqual(by_key["cage|e (d+e)"]["value"], "E")
        kinds = {l["column"]: l["kind"] for l in result["loci"]}
        self.assertEqual(kinds, {"Geneα": "floxed", "Tcre": "transgene"})

    def test_row_checks(self):
        result = self.run_it()
        self.assertIn("duplicate_rows", self.codes(result, "204"))
        self.assertIn("lost_tag", self.codes(result, "203"))
        self.assertEqual(self.mouse(result, "205")["level"], "error")
        self.assertIn("exit_needs_date", self.codes(result, "205"))
        self.assertEqual([f["uid"] for f in result["founders"]], ["F1", "Mouse 9", "WT-BP-2"])
        wt = next(f for f in result["founders"] if f["uid"] == "WT-BP-2")
        self.assertEqual(wt["genotypes"], {"Geneα": "+/+", "Tcre": "0/0"})
        self.assertFalse(result["summary"]["ready"])

    def test_mendelian_exclusion_is_flagged(self):
        bad = mouse_row("P1", "G", 206, "M", d(40), 101, 103, "+/+", "Cre-")  # fl/+ x fl/+ can give +/+: fine
        impossible = mouse_row("P1", "G", 207, "M", d(40), 102, 103, "fl/fl", "Cre-")  # mom 102 is male
        self.parsed = read_workbook(build_workbook(extra_rows=[bad, impossible]), "colony.xlsx")
        result = self.run_it()
        self.assertNotIn("genotype_exclusion", self.codes(result, "206"))
        self.assertIn("parent_wrong_sex", self.codes(result, "207"))
        # fl/fl from fl/+ x +/+ (sire 102 is +/+) can't happen
        self.parsed = read_workbook(build_workbook(extra_rows=[
            mouse_row("P1", "G", 208, "M", d(40), 101, 102, "fl/fl", "Cre-")]), "colony.xlsx")
        self.assertIn("genotype_exclusion", self.codes(self.run_it(), "208"))

    def test_pair_becomes_mating_with_litter_and_placeholder_pair_is_history(self):
        result = self.run_it()
        pairs = {p["cage"]: p for p in result["pairs"]}
        self.assertNotEqual(pairs["BP-1"]["level"], "history")
        self.assertEqual(pairs["BP-1"]["litter_plan"]["born"], 6)
        self.assertEqual(pairs["BP-1"]["litter_plan"]["weaned"], 6)       # "2 (M)" + "4 (F)"
        self.assertIn("litter_counts_text", {i["code"] for i in pairs["BP-1"]["issues"]})
        # WT x Mouse 9 is a real pair now (untagged WT dam gets a founder), but it has no date.
        self.assertEqual(pairs["BP-2"]["level"], "error")
        self.assertIn("pair_needs_date", {i["code"] for i in pairs["BP-2"]["issues"]})
        stand_in = self.run_it(settings={"values": {"parent|mouse 9": "placeholder"}})
        self.assertEqual({p["cage"]: p for p in stand_in["pairs"]}["BP-2"]["level"], "history")

    def test_x_linked_males(self):
        extra = [mouse_row("P1", "G", 209, "M", d(40), 101, 103, "fl/fl", "Cre-")]
        self.parsed = read_workbook(build_workbook(extra_rows=extra), "colony.xlsx")
        result = self.run_it(settings={"loci": {"Geneα": {"symbol": "Geneα", "kind": "floxed",
                                                          "inheritance": "x_linked"}}})
        self.assertEqual(self.mouse(result, "209")["genotypes"]["Geneα"], "fl/Y")
        self.assertIn("x_linked_male", self.codes(result, "209"))
        self.assertIn("x_linked_male_het", self.codes(result, "103"))       # a male can't be fl/+
        self.assertEqual(self.mouse(result, "103")["level"], "error")
        choices = {o["value"] for o in next(m for m in result["mappings"] if m["key"] == "locus:Geneα|fl/+")["options"]}
        self.assertIn("fl/Y", choices)

    def test_skipping_a_founder_unlinks_its_offspring(self):
        result = self.run_it(decisions={"founder:F1": {"skip": True}})
        f1 = next(f for f in result["founders"] if f["uid"] == "F1")
        self.assertEqual(f1["level"], "skipped")
        self.assertIn("parent_skipped", self.codes(result, "101"))
        self.assertEqual(result["plan"]["founders"], 2)

    def test_listed_pups_mean_the_litter_was_weaned(self):
        pair = next(r for s in self.parsed["sheets"] if s["kind"] == "pairs" for r in s["rows"] if r["mom"] == "101")
        pair["date_weaned"] = ""
        result = self.run_it()
        bp1 = {p["cage"]: p for p in result["pairs"]}["BP-1"]
        self.assertIn("wean_date_guessed", {i["code"] for i in bp1["issues"]})
        self.assertEqual(bp1["litter_plan"]["weaned_on"], (d(40) + timedelta(days=21)).isoformat())

    def test_capacity_counts_mice_already_in_the_cage(self):
        self.assertNotIn("cage_over_capacity", self.codes(self.run_it(), "201"))
        result = self.run_it(existing_occupants={"C": 3})
        self.assertIn("cage_over_capacity", self.codes(result, "201"))

    def test_genotype_text_and_single_plus(self):
        loci = [{"symbol": "Genea", "column": "Genea"}, {"symbol": "Tcre", "column": "T-Cre"},
                {"symbol": "Geneb1", "column": "GENEB1"}]
        self.assertEqual(parse_genotype_text("Genea fl/+", loci), {"Genea": "fl/+"})
        self.assertEqual(parse_genotype_text("Geneb1 (fl/+); T Cre +", loci), {"Tcre": "+", "Geneb1": "fl/+"})
        self.assertEqual(parse_genotype_text("+/+; Cre+; Tg", loci),
                         {"Genea": "+/+", "Tcre": "Cre+", "Geneb1": "Tg"})
        self.assertEqual(propose_genotype("+", "floxed")[:2], ("+/+", "confirm"))
        self.assertEqual(infer_locus_kind(["Tg", "+/+", "wt"], "Geneb1", ["Geneb1 (fl/+)"])[:2], ("transgene", False))

    def test_male_in_two_cages_is_one_rotating_male(self):
        # 103 sires BP-1 (paired 65 d ago), then moves to BP-3 with founder F2 (paired 30 d ago).
        rotation = ["P1", "BP-3", "F2", "fl/+; Cre-", 103, "fl/+; Cre-", d(30), "Yes", d(5), 4, None, None]
        self.parsed = read_workbook(build_workbook(extra_pairs=[rotation]), "colony.xlsx")
        result = self.run_it()
        pairs = {p["cage"]: p for p in result["pairs"]}
        self.assertNotEqual(pairs["BP-3"]["level"], "history")
        self.assertIn("rotating_sire", {i["code"] for i in pairs["BP-3"]["issues"]})
        self.assertEqual(pairs["BP-1"]["sire_stay"], {"joined": d(65).isoformat(), "left": d(30).isoformat()})
        self.assertEqual(self.mouse(result, "103")["breeding_cage"], "BP-3")      # he ends up in the last cage
        # Edit BP-3's pairing date in review: he left BP-1 before BP-1's litter was conceived.
        moved_early = self.run_it(decisions={
            next(p["key"] for p in result["pairs"] if p["cage"] == "BP-3"): {"edits": {"date_paired": d(64).isoformat()}}})
        bp1 = {p["cage"]: p for p in moved_early["pairs"]}["BP-1"]
        self.assertIn("litter_paternity_unclear", {i["code"] for i in bp1["issues"]})

    def test_existing_mouse_is_an_error(self):
        result = self.run_it(existing_mice={"201"})
        self.assertIn("already_in_colony", self.codes(result, "201"))


class ImportApiTests(APITestCase):
    def setUp(self):
        users = get_user_model()
        self.lab = Lab.objects.create(name="Import Lab", id_prefix="IL")
        self.other_lab = Lab.objects.create(name="Other Lab", id_prefix="OL")
        self.manager = users.objects.create_user("manager", password="not-a-real-pass-1")
        self.member = users.objects.create_user("member", password="not-a-real-pass-1")
        self.outsider = users.objects.create_user("outsider", password="not-a-real-pass-1")
        Membership.objects.create(user=self.manager, lab=self.lab, role="manager")
        Membership.objects.create(user=self.member, lab=self.lab, role="member")
        Membership.objects.create(user=self.outsider, lab=self.other_lab, role="manager")

    def upload(self, user=None, content=None, name="colony.xlsx"):
        self.client.force_authenticate(user or self.manager)
        file = SimpleUploadedFile(name, content if content is not None else build_workbook())
        return self.client.post("/api/imports/", {"file": file, "lab": self.lab.pk}, format="multipart")

    def decide(self, batch_id, **body):
        response = self.client.post(f"/api/imports/{batch_id}/decide/", body, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["analysis"]

    def resolve_everything(self, batch_id, analysis):
        for entry in analysis["mappings"]:
            if entry["level"] == "confirm":
                analysis = self.decide(batch_id, type="confirm_mapping", key=entry["key"])
        for locus in analysis["loci"]:
            if locus["level"] == "confirm":
                analysis = self.decide(batch_id, type="confirm_locus", column=locus["column"])
        analysis = self.decide(batch_id, type="row", key="mouse:205", action="edit",
                               edits={"event_date": d(20).isoformat()})
        bp2 = next(p for p in analysis["pairs"] if p["cage"] == "BP-2")
        analysis = self.decide(batch_id, type="row", key=bp2["key"], action="skip")
        for code in list(analysis["open_issue_codes"]):
            analysis = self.decide(batch_id, type="confirm_code", code=code)
        return analysis

    def test_upload_review_commit(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.content)
        batch_id = response.data["id"]
        analysis = response.data["analysis"]
        self.assertFalse(analysis["summary"]["ready"])
        self.assertEqual(Mouse.objects.filter(lab=self.lab).count(), 0)   # nothing written during review

        early = self.client.post(f"/api/imports/{batch_id}/commit/")
        self.assertEqual(early.status_code, 400)
        self.assertIn("still need a decision", early.data["detail"])

        analysis = self.resolve_everything(batch_id, analysis)
        self.assertTrue(analysis["summary"]["ready"], analysis["summary"])
        with self.captureOnCommitCallbacks(execute=True):
            done = self.client.post(f"/api/imports/{batch_id}/commit/")
        self.assertEqual(done.status_code, 200, done.content)
        self.assertEqual(done.data["status"], "committed")

        mice = {m.uid: m for m in Mouse.objects.filter(lab=self.lab)}
        self.assertEqual(set(mice), {"F1", "Mouse 9", "101", "102", "103", "201", "202", "203", "204", "205"})
        self.assertEqual(mice["201"].dam, mice["101"])
        self.assertEqual(mice["201"].sire, mice["103"])
        self.assertEqual(mice["101"].sire, mice["Mouse 9"])       # untagged founder known by name
        self.assertIsNone(mice["205"].dam)                        # untagged WT mother: no link
        self.assertIn("untagged wild type", mice["205"].notes)
        self.assertEqual(mice["102"].status, "euthanized")
        self.assertEqual(mice["102"].exit_date, d(30))
        self.assertEqual(mice["205"].exit_date, d(20))            # from the edit
        self.assertEqual(mice["204"].status, "alive")             # "Transferred" = moved
        self.assertEqual(mice["204"].cage.barcode, "E")
        self.assertEqual(mice["201"].extra, {"project": "P1"})
        self.assertEqual(Genotype.objects.get(mouse=mice["201"], locus__symbol="Tcre").value, "Tg/?")
        self.assertEqual(Genotype.objects.get(mouse=mice["202"], locus__symbol="Geneα").status, "pending")

        mating = Mating.objects.get(lab=self.lab)
        self.assertEqual(mating.cage.barcode, "BP-1")
        self.assertEqual({mice["101"].cage.barcode, mice["103"].cage.barcode}, {"BP-1"})
        litter = Litter.objects.get(mating=mating)
        self.assertEqual((litter.status, litter.born_total, litter.weaned_count), ("weaned", 6, 6))
        # 205's mother is the "WT" placeholder, so it isn't linked to this litter.
        self.assertEqual(set(litter.pups.values_list("uid", flat=True)), {"201", "202", "203", "204"})
        self.assertEqual(Cage.objects.get(lab=self.lab, barcode="A").status, "closed")   # only exited + breeder
        self.assertTrue(Event.objects.filter(lab=self.lab, kind="import.committed").exists())
        self.assertEqual(self.client.post(f"/api/imports/{batch_id}/commit/").status_code, 400)

    def test_commit_rotating_male(self):
        rotation = ["P1", "BP-3", "F2", "fl/+; Cre-", 103, "fl/+; Cre-", d(30), "Yes", d(5), 4, None, None]
        batch_id = self.upload(content=build_workbook(extra_pairs=[rotation])).data["id"]
        analysis = self.resolve_everything(batch_id, self.client.get(f"/api/imports/{batch_id}/").data["analysis"])
        self.assertTrue(analysis["summary"]["ready"], analysis["summary"])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(f"/api/imports/{batch_id}/commit/").status_code, 200)
        stud = Mouse.objects.get(lab=self.lab, uid="103")
        self.assertEqual(stud.cage.barcode, "BP-3")
        bp1, bp3 = (Mating.objects.get(lab=self.lab, cage__barcode=c) for c in ("BP-1", "BP-3"))
        self.assertEqual((bp1.status, bp1.current("sire"), bp1.breeders("sire")), ("active", [], [stud]))
        self.assertEqual(bp3.current("sire"), [stud])
        self.assertEqual(Litter.objects.get(mating=bp1).sire, stud)     # conceived while he was in BP-1
        self.assertEqual(Litter.objects.get(mating=bp3).sire, stud)

    def test_skipping_instead_of_fixing(self):
        batch_id = self.upload().data["id"]
        analysis = self.decide(batch_id, type="row", key="mouse:205", action="skip")
        self.assertEqual(next(m for m in analysis["mice"] if m["uid"] == "205")["level"], "skipped")

    def test_member_cannot_import_and_other_lab_cannot_see(self):
        self.assertEqual(self.upload(user=self.member).status_code, 403)
        batch_id = self.upload().data["id"]
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.client.get(f"/api/imports/{batch_id}/").status_code, 404)
        self.client.force_authenticate(self.member)
        # Raw spreadsheet rows are for managers only.
        self.assertEqual(self.client.get(f"/api/imports/{batch_id}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/imports/{batch_id}/commit/").status_code, 404)

    def test_decisions_are_audited_and_edits_are_checked(self):
        batch_id = self.upload().data["id"]
        self.decide(batch_id, type="row", key="mouse:205", action="skip")
        self.assertTrue(Event.objects.filter(lab=self.lab, kind="import.decided", actor=self.manager).exists())
        for edits in ({"genotypes": "x"}, {"genotypes": {"Not a column": "fl/+"}}, {"notes": ["a"]},
                      {"cage": "x" * 500}):
            response = self.client.post(f"/api/imports/{batch_id}/decide/",
                                        {"type": "row", "key": "mouse:201", "action": "edit", "edits": edits},
                                        format="json")
            self.assertEqual(response.status_code, 400, edits)
        self.assertEqual(self.client.post(f"/api/imports/{batch_id}/discard/").status_code, 200)
        self.assertEqual(ImportBatch.objects.get(pk=batch_id).parsed, {})
        self.assertTrue(Event.objects.filter(lab=self.lab, kind="import.discarded").exists())

    def test_refuses_zip_bombs_and_huge_bodies(self):
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/worksheets/sheet1.xml", b"<c/>" * 30_000_000)   # 120 MB of XML, ~120 KB zipped
        response = self.upload(content=bomb.getvalue())
        self.assertEqual(response.status_code, 400)
        self.client.force_authenticate(self.manager)
        response = self.client.post("/api/imports/", data=b"x", content_type="application/octet-stream",
                                    CONTENT_LENGTH=str(50 * 1024 * 1024))
        self.assertEqual(response.status_code, 400)

    def test_rejects_other_file_types_and_garbage(self):
        self.assertEqual(self.upload(content=b"MZ...", name="colony.exe").status_code, 400)
        bad = self.upload(content=b"not really a workbook", name="colony.xlsx")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("couldn't read this file", str(bad.data["file"]))

    def test_invalid_decisions(self):
        batch_id = self.upload().data["id"]
        response = self.client.post(f"/api/imports/{batch_id}/decide/",
                                    {"type": "mapping", "key": "locus:Tcre|cre+", "value": "banana"}, format="json")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(f"/api/imports/{batch_id}/decide/",
                                    {"type": "row", "key": "mouse:201", "action": "edit", "edits": {"uid": "X"}},
                                    format="json")
        self.assertEqual(response.status_code, 400)


class ImportServiceTests(TestCase):
    def setUp(self):
        self.lab = Lab.objects.create(name="Svc Lab", id_prefix="SV")

    def test_import_mouse_checks_parents_and_exit(self):
        dad = services.import_mouse(self.lab, uid="D1", sex="M", dob=d(200))
        with self.assertRaisesMessage(services.ColonyError, "is not female"):
            services.import_mouse(self.lab, uid="K1", sex="F", dob=d(50), dam=dad)
        with self.assertRaisesMessage(services.ColonyError, "needs a date"):
            services.import_mouse(self.lab, uid="K2", sex="F", dob=d(50), exit_status="euthanized")
        with self.assertRaisesMessage(services.ColonyError, "already exists"):
            services.import_mouse(self.lab, uid="D1", sex="M")
        gone = services.import_mouse(self.lab, uid="K3", sex="F", dob=d(50), sire=dad, exit_status="euthanized",
                                     exit_date=d(5))
        self.assertEqual((gone.status, gone.sire), ("euthanized", dad))
        self.assertEqual(Event.objects.filter(mouse=gone).values_list("kind", flat=True).count(), 2)

    def test_pending_genotype_never_overwrites_a_result(self):
        from colony.models import Allele, Locus
        locus = Locus.objects.create(lab=self.lab, symbol="Gx")
        Allele.objects.create(locus=locus, symbol="+", is_wild_type=True)
        Allele.objects.create(locus=locus, symbol="fl")
        mouse = services.import_mouse(self.lab, uid="P1", sex="F", dob=d(30))
        services.mark_genotype_pending(mouse, locus)
        services.record_genotype(mouse, locus, "fl/+")
        with self.assertRaisesMessage(services.ColonyError, "already has a confirmed genotype"):
            services.mark_genotype_pending(mouse, locus)

    def test_wean_history_guards(self):
        sire = services.import_mouse(self.lab, uid="S1", sex="M", dob=d(200))
        dam = services.import_mouse(self.lab, uid="M1", sex="F", dob=d(200))
        mating = services.setup_mating(self.lab, sire=sire, dams=[dam], setup_date=d(100))
        litter = services.record_litter(mating, birth_date=d(60), born_total=3, dam=dam)
        pups = [services.import_mouse(self.lab, uid=f"Q{i}", sex="F", dob=d(60), dam=dam) for i in range(3)]
        with self.assertRaisesMessage(services.ColonyError, "in the future"):
            services.record_wean_history(litter, weaned_on=d(-2), weaned_count=3, pups=pups)
        with self.assertRaisesMessage(services.ColonyError, "only 2 weaned"):
            services.record_wean_history(litter, weaned_on=d(39), weaned_count=2, pups=pups)
        dam2 = services.import_mouse(self.lab, uid="M2", sex="F", dob=d(200))
        other = Litter.objects.create(lab=self.lab, mating=mating, dam=dam2, birth_date=d(60), born_total=1,
                                      born_alive=1)
        pups[0].litter = other
        pups[0].save(update_fields=["litter"])
        with self.assertRaisesMessage(services.ColonyError, "already belongs to another litter"):
            services.record_wean_history(litter, weaned_on=d(39), weaned_count=3, pups=pups)

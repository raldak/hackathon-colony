"""The genotyping file reader, on the shapes real platforms export."""

from __future__ import annotations

from django.test import SimpleTestCase

from addons.intake import csv_reader


class WideFileTests(SimpleTestCase):
    """One row per animal, one column per assay: what Transnetyx-style exports look like."""

    FILE = ("Sample Code,Dele1,Cre,Result Date\r\n"
            "SYN-0001,HOM,POS,2026-03-04\r\n"
            "SYN-0002,HET,NEG,2026-03-04\r\n"
            "SYN-0003,WT,FAIL,2026-03-04\r\n")

    def test_it_finds_the_animal_column_and_the_assays(self):
        reading = csv_reader.parse(self.FILE)
        self.assertEqual(reading.shape, "wide")
        self.assertEqual(reading.animal_column, "Sample Code")
        self.assertEqual(reading.assays, ["Dele1", "Cre"], "the date column is not an assay")
        self.assertEqual(len(reading.results), 6, "3 animals x 2 assays")

    def test_it_reads_calls_as_copy_number_without_naming_an_allele(self):
        by = {(r.animal, r.assay): r for r in csv_reader.parse(self.FILE).results}
        self.assertEqual(by[("SYN-0001", "Dele1")].meaning, "two copies")
        self.assertEqual(by[("SYN-0002", "Dele1")].meaning, "one copy")
        self.assertEqual(by[("SYN-0003", "Dele1")].meaning, "no copies")
        self.assertEqual(by[("SYN-0003", "Cre")].meaning, "no call")

    def test_a_positive_call_does_not_claim_a_zygosity(self):
        """A positive Cre PCR says the allele is there, not whether there are one or two copies."""
        by = {(r.animal, r.assay): r for r in csv_reader.parse(self.FILE).results}
        self.assertEqual(by[("SYN-0001", "Cre")].meaning, "present, zygosity not stated")

    def test_it_keeps_what_the_file_actually_said(self):
        first = csv_reader.parse(self.FILE).results[0]
        self.assertEqual(first.reported, "HOM")
        self.assertEqual(first.row, 2, "row 1 is the header")


class TallFileTests(SimpleTestCase):
    FILE = ("Animal ID\tAssay\tResult\n"
            "SYN-0001\tDele1\tHomozygous\n"
            "SYN-0001\tCre\tNegative\n")

    def test_tabs_and_one_row_per_result(self):
        reading = csv_reader.parse(self.FILE)
        self.assertEqual(reading.shape, "tall")
        self.assertEqual(reading.assays, ["Dele1", "Cre"])
        self.assertEqual([r.meaning for r in reading.results], ["two copies", "no copies"])


class UnreadableFileTests(SimpleTestCase):
    def assert_says(self, text, fragment):
        with self.assertRaises(csv_reader.ReadError) as caught:
            csv_reader.parse(text)
        self.assertIn(fragment, str(caught.exception))

    def test_an_empty_file(self):
        self.assert_says("", "empty")

    def test_a_header_with_no_rows(self):
        self.assert_says("Animal ID,Dele1", "no results")

    def test_no_column_names_the_animal(self):
        """The message lists the headers it did find, so the person can see what to fix."""
        with self.assertRaises(csv_reader.ReadError) as caught:
            csv_reader.parse("Plate,Well,Ct\nA,1,22.4\n")
        message = str(caught.exception)
        self.assertIn("No column names the animal", message)
        self.assertIn("Plate", message)

    def test_a_row_with_no_animal_is_reported_rather_than_dropped_silently(self):
        reading = csv_reader.parse("Animal ID,Dele1\nSYN-0001,HET\n,HOM\n")
        self.assertEqual(len(reading.results), 1)
        self.assertEqual(reading.problems, ["Row 3 names no animal, so it was left out."])

    def test_a_photograph_is_sent_to_the_gel_reader_instead(self):
        """People drop a gel photo on the wrong box. Saying so beats reading PNG bytes as a table."""
        with self.assertRaises(csv_reader.ReadError) as caught:
            csv_reader.parse(b"\x89PNG\r\n\x1a\n\x00\x00\x00\xff\xfe\xfd")
        self.assertIn("gel", str(caught.exception))

    def test_an_excel_workbook_says_to_save_it_as_csv(self):
        with self.assertRaises(csv_reader.ReadError) as caught:
            csv_reader.parse(b"PK\x03\x04\x14\x00\x00\x00\x08\x00")
        self.assertIn("Save it as CSV", str(caught.exception))

import unittest
from datetime import date, timedelta

from colony_core.generations import Generation, offspring_generation
from colony_core.policy import ColonyPolicy, billable_days, breeder_problems, split_into_cages, wean_stage


class GenerationTests(unittest.TestCase):
    def test_round_trip(self):
        for text in ("F1", "F2", "N2", "N6", "N5F1", "N10F3", "N5F1*"):
            self.assertEqual(str(Generation.parse(text)), text)
        self.assertEqual(str(Generation.parse("n1f1")), "F2")  # N1 == F1
        self.assertIsNone(Generation.parse("F0"))
        self.assertIsNone(Generation.parse("mixed"))
        self.assertTrue(Generation.parse("N10").is_congenic)

    def test_offspring(self):
        g = Generation.parse
        b6, fvb = Generation(inbred="C57BL/6J"), Generation(inbred="FVB/NJ")
        self.assertEqual(str(offspring_generation(b6, b6)), "C57BL/6J")
        self.assertEqual(str(offspring_generation(b6, fvb)), "F1")
        self.assertEqual(str(offspring_generation(g("F1"), g("F1"))), "F2")
        self.assertEqual(str(offspring_generation(g("F1"), b6)), "N2")
        self.assertEqual(str(offspring_generation(b6, g("N5F2"))), "N6")
        self.assertEqual(str(offspring_generation(g("N6"), g("N6"))), "N6F1")
        self.assertEqual(str(offspring_generation(g("N5"), g("N6"))), "N5F1*")
        self.assertIsNone(offspring_generation(g("N5"), None))


class PolicyTests(unittest.TestCase):
    def test_overrides_are_validated(self):
        self.assertEqual(ColonyPolicy.from_overrides({"wean_age_days": 24}).wean_age_days, 24)
        with self.assertRaises(ValueError):
            ColonyPolicy.from_overrides({"wean_age": 24})

    def test_wean_stages(self):
        p, born = ColonyPolicy(), date(2026, 1, 1)

        def stage(age):
            return wean_stage(born, born + timedelta(days=age), p)

        self.assertIsNone(stage(10))
        self.assertEqual(stage(18), "upcoming")
        self.assertEqual(stage(21), "due")
        self.assertEqual(stage(28), "due")
        self.assertEqual(stage(29), "overdue")

    def test_split_avoids_single_housing(self):
        self.assertEqual(split_into_cages(6, 5), [3, 3])
        self.assertEqual(split_into_cages(7, 5), [4, 3])
        self.assertEqual(split_into_cages(5, 5), [5])
        self.assertEqual(split_into_cages(0, 5), [])

    def test_breeder_checks(self):
        p, today = ColonyPolicy(), date(2026, 6, 1)
        ok = breeder_problems(sex="F", required_sex="F", alive=True, dob=today - timedelta(days=60),
                              on=today, in_active_mating=False, policy=p)
        self.assertEqual(ok, [])
        bad = breeder_problems(sex="M", required_sex="F", alive=True, dob=today - timedelta(days=30),
                               on=today, in_active_mating=True, policy=p)
        self.assertEqual(len(bad), 3)

    def test_billable_days(self):
        start, end = date(2026, 3, 1), date(2026, 3, 31)
        self.assertEqual(billable_days(date(2026, 3, 5), date(2026, 3, 10), start, end), 6)
        self.assertEqual(billable_days(date(2026, 1, 1), None, start, end), 31)
        self.assertEqual(billable_days(date(2026, 4, 2), None, start, end), 0)


if __name__ == "__main__":
    unittest.main()

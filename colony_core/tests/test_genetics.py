import math
import unittest
from fractions import Fraction as F

from colony_core.genetics import (FEMALE, MALE, GenotypeError, Inheritance, Locus, breeding_cages_needed,
                                  check_parentage, cross, litters_needed, normalize, parse, poisson_sf)

DELE1 = Locus("Dele1")
CRE = Locus("Cre")
XGFP = Locus("XGfp", Inheritance.X_LINKED, chromosome="X")
YMUT = Locus("Ymut", Inheritance.Y_LINKED)
MT = Locus("mtDNA", Inheritance.MITOCHONDRIAL)


class NotationTests(unittest.TestCase):
    def test_order_insensitive(self):
        self.assertEqual(normalize("+/fl"), "fl/+")
        self.assertEqual(normalize("0/Tg"), "Tg/0")
        self.assertEqual(parse("+/fl", DELE1, MALE), ("fl", "+"))

    def test_x_linked_males_are_hemizygous(self):
        self.assertEqual(parse("Y/Gfp", XGFP, MALE), ("Gfp", "Y"))
        self.assertEqual(parse("Gfp/Y", XGFP, "U"), ("Gfp", "Y"))  # sex read off the genotype
        with self.assertRaises(GenotypeError):
            parse("Gfp/+", XGFP, MALE)
        with self.assertRaises(GenotypeError):
            parse("Gfp/Y", XGFP, FEMALE)

    def test_malformed(self):
        for bad in ("fl", "fl/fl/+", "fl/", ""):
            with self.assertRaises(GenotypeError):
                parse(bad, DELE1, MALE)
        with self.assertRaises(GenotypeError):
            parse("fl/Y", DELE1, MALE)  # Y only belongs at X-linked loci


class CrossTests(unittest.TestCase):
    def test_het_intercross(self):
        r = cross([DELE1], {"Dele1": "fl/+"}, {"Dele1": "+/fl"})
        self.assertEqual(r.marginal("Dele1"), {"fl/+": F(1, 2), "fl/fl": F(1, 4), "+/+": F(1, 4)})

    def test_conditional_knockout_scheme(self):
        # fl/fl; Cre+ sire x fl/fl dam: half the pups are experimental (fl/fl; Tg/0)
        r = cross([DELE1, CRE], {"Dele1": "fl/fl", "Cre": "Tg/0"}, {"Dele1": "fl/fl", "Cre": "0/0"})
        self.assertEqual(r.probability({"Dele1": "fl/fl", "Cre": "Tg/0"}), F(1, 2))
        self.assertEqual(r.probability({"Dele1": "fl/fl", "Cre": "0/Tg"}, sex=MALE), F(1, 4))
        self.assertEqual(r.determined("Dele1", MALE), "fl/fl")
        self.assertIsNone(r.determined("Cre", MALE))
        self.assertEqual(sum(o.probability for o in r.outcomes), 1)

    def test_target_forms(self):
        r = cross([CRE], {"Cre": "Tg/0"}, {"Cre": "Tg/0"})
        self.assertEqual(r.probability({"Cre": lambda g: "Tg" in g}), F(3, 4))
        self.assertEqual(r.probability({"Cre": ["Tg/Tg", "0/Tg"]}), F(3, 4))
        with self.assertRaises(KeyError):
            r.probability({"Dele1": "fl/fl"})

    def test_x_linked(self):
        # carrier dam x wild-type sire: half the sons are hemizygous, half the daughters carriers
        r = cross([XGFP], {"XGfp": "+/Y"}, {"XGfp": "Gfp/+"})
        self.assertEqual(r.marginal("XGfp", MALE), {"Gfp/Y": F(1, 2), "+/Y": F(1, 2)})
        self.assertEqual(r.marginal("XGfp", FEMALE), {"Gfp/+": F(1, 2), "+/+": F(1, 2)})
        self.assertEqual(r.probability({"XGfp": "Gfp/Y"}), F(1, 4))

    def test_y_linked_and_mitochondrial(self):
        # irrelevant parents (dam at a Y locus, sire at mtDNA) need no genotype
        r = cross([YMUT, MT], {"Ymut": "m"}, {"mtDNA": "mtNZB"})
        self.assertEqual(r.marginal("Ymut", MALE), {"m": 1})
        self.assertEqual(r.marginal("Ymut", FEMALE), {"-": 1})
        self.assertEqual(r.marginal("mtDNA"), {"mtNZB": 1})

    def test_unresolved_or_missing_parent_blocks_prediction(self):
        with self.assertRaises(GenotypeError):
            cross([CRE], {"Cre": "Tg/?"}, {"Cre": "0/0"})
        with self.assertRaises(GenotypeError):
            cross([CRE], {}, {"Cre": "0/0"})

    def test_linkage_warning(self):
        a = Locus("GeneA", chromosome="chr4", position_cm=40.0)
        b = Locus("GeneB", chromosome="4", position_cm=45.0)
        r = cross([a, b], {"GeneA": "m/+", "GeneB": "m/+"}, {"GeneA": "+/+", "GeneB": "+/+"})
        self.assertEqual(len(r.warnings), 1)
        self.assertIn("chr 4", r.warnings[0])


class ParentageTests(unittest.TestCase):
    def test_autosomal(self):
        self.assertFalse(check_parentage(DELE1, "fl/+", MALE, "fl/fl", "fl/fl"))
        self.assertTrue(check_parentage(DELE1, "fl/fl", MALE, "fl/+", "fl/+"))
        self.assertFalse(check_parentage(DELE1, "+/+", FEMALE, None, "fl/fl"))  # one typed parent can exclude
        self.assertIsNone(check_parentage(DELE1, "+/+", FEMALE, None, None))
        self.assertTrue(check_parentage(CRE, "Tg/?", MALE, "Tg/0", "0/0"))     # '?' is a wildcard

    def test_sex_linked(self):
        self.assertFalse(check_parentage(XGFP, "Gfp/Y", MALE, "Gfp/Y", "+/+"))  # sons' X is maternal
        self.assertTrue(check_parentage(XGFP, "Gfp/+", FEMALE, "Gfp/Y", "+/+"))
        self.assertFalse(check_parentage(MT, "mtA", MALE, None, "mtB"))
        self.assertIsNone(check_parentage(YMUT, "-", FEMALE, "m", None))


class PlanningTests(unittest.TestCase):
    def test_litters_needed_is_minimal(self):
        p, n, size, conf = 0.25, 10, 6.0, 0.9
        k = litters_needed(p, n, size, conf)
        self.assertGreaterEqual(poisson_sf(n, k * size * p), conf)
        self.assertLess(poisson_sf(n, (k - 1) * size * p), conf)
        self.assertGreaterEqual(litters_needed(p, n, size, 0.99), k)

    def test_poisson_sf(self):
        self.assertAlmostEqual(poisson_sf(1, 2.0), 1 - math.exp(-2.0))
        self.assertEqual(poisson_sf(0, 3.0), 1.0)

    def test_cages(self):
        # 60 days to the last acceptable birth: first litter ~day 24, another ~24 d later
        self.assertEqual(breeding_cages_needed(9, 60), 5)
        self.assertEqual(breeding_cages_needed(9, 60, dams_per_cage=2), 3)


if __name__ == "__main__":
    unittest.main()

"""Males moved between breeding cages; breeding cages that run without a male for a while."""

from colony import services
from colony.models import Event, MatingMember

from .test_workflows import ColonyTestCase


class RotatingSireTests(ColonyTestCase):
    def test_female_only_breeding_cage_then_add_a_male(self):
        dam = self.founder("F", {"Dele1": "fl/fl", "Cre": "0/0"})
        mating = services.setup_mating(self.lab, sire=None, dams=[dam], setup_date=self.ago(60))
        self.assertEqual(mating.current("sire"), [])
        sire = self.founder("M", {"Dele1": "fl/fl", "Cre": "Tg/0"})
        services.add_sire(mating, sire, on=self.ago(50))
        sire.refresh_from_db()
        self.assertEqual(sire.cage, mating.cage)
        litter = services.record_litter(mating, birth_date=self.ago(25), born_total=6)
        self.assertEqual((litter.sire, litter.paternity_uncertain), (sire, False))

    def test_male_rotates_and_each_litter_gets_the_male_present_at_conception(self):
        stud = self.founder("M", {"Dele1": "fl/fl", "Cre": "Tg/0"}, age=200)
        dam_a = self.founder("F", {"Dele1": "fl/fl", "Cre": "0/0"}, age=200)
        dam_b = self.founder("F", {"Dele1": "fl/fl", "Cre": "0/0"}, age=200)
        cage_a = services.setup_mating(self.lab, sire=stud, dams=[dam_a], setup_date=self.ago(80))
        cage_b = services.setup_mating(self.lab, sire=None, dams=[dam_b], setup_date=self.ago(80))
        services.add_sire(cage_b, stud, on=self.ago(70))            # leaves A the same day
        self.assertEqual(MatingMember.objects.filter(mouse=stud, left_on__isnull=True).get().mating, cage_b)
        self.assertEqual(cage_a.status, "active")                   # A keeps breeding without him

        # A's litter was conceived while he was there (80 -> 70 d ago, born 52 d ago = conceived ~71 d ago).
        a_litter = services.record_litter(cage_a, birth_date=self.ago(52), born_total=5)
        self.assertEqual(a_litter.sire, stud)
        self.assertFalse(a_litter.paternity_uncertain)
        # A litter born 20 d ago in A was conceived ~39 d ago, when no male was in A.
        orphan = services.record_litter(cage_a, birth_date=self.ago(20), born_total=4)
        self.assertTrue(orphan.paternity_uncertain)
        self.assertIsNone(orphan.sire)

        # He goes back to A later: the same mouse can rejoin a mating.
        services.add_sire(cage_a, stud, on=self.ago(10))
        self.assertEqual(MatingMember.objects.filter(mating=cage_a, mouse=stud).count(), 2)
        self.assertEqual(cage_a.breeders("sire"), [stud])
        self.assertTrue(Event.objects.filter(kind="mating.sire_added", mating=cage_a).exists())

    def test_two_males_around_conception_means_paternity_uncertain(self):
        first = self.founder("M", {"Dele1": "fl/fl", "Cre": "Tg/0"})
        second = self.founder("M", {"Dele1": "fl/fl", "Cre": "0/0"})
        dam = self.founder("F", {"Dele1": "fl/fl", "Cre": "0/0"})
        mating = services.setup_mating(self.lab, sire=first, dams=[dam], setup_date=self.ago(60))
        services.remove_sire(mating, on=self.ago(40))
        services.add_sire(mating, second, on=self.ago(39))
        litter = services.record_litter(mating, birth_date=self.ago(20), born_total=6)   # conceived ~39 d ago
        self.assertTrue(litter.paternity_uncertain)
        services.confirm_paternity(litter, sire=second)
        litter.refresh_from_db()
        self.assertEqual(litter.sire, second)
        pups = services.wean_litter(litter, males=3, females=3)
        self.assertTrue(all(p.sire == second for p in pups))

    def test_remove_sire_moves_him_out_and_guards(self):
        sire, dam, mating = self.pair(setup_days_ago=30)
        moved = services.remove_sire(mating, on=self.ago(5))
        self.assertNotEqual(moved.cage, mating.cage)
        self.assertEqual(moved.cage.kind, "holding")
        with self.assertRaisesMessage(services.ColonyError, "no male in the cage"):
            services.remove_sire(mating)
        other = self.founder("M", {"Dele1": "fl/fl", "Cre": "0/0"})
        services.add_sire(mating, other, on=self.ago(2))
        with self.assertRaisesMessage(services.ColonyError, "already has a male"):
            services.add_sire(mating, sire, on=self.ago(1))
        with self.assertRaisesMessage(services.ColonyError, "is a dam"):
            other_mating = services.setup_mating(self.lab, sire=None, dams=[self.founder("F", {})],
                                                 setup_date=self.ago(3))
            services.add_sire(other_mating, dam)

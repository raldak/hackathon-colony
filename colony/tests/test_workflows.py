from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from colony import events, services
from colony.census import cage_census
from colony.models import Allele, CustomField, Event, Genotype, Lab, Litter, Locus, Strain, Task
from colony.rules import run_rules


class ColonyTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.lab = Lab.objects.create(name="Test Lab", id_prefix="T")
        cls.dele1 = Locus.objects.create(lab=cls.lab, symbol="Dele1")
        cls.cre = Locus.objects.create(lab=cls.lab, symbol="Cre")
        Allele.objects.bulk_create([
            Allele(locus=cls.dele1, symbol="+", is_wild_type=True), Allele(locus=cls.dele1, symbol="fl"),
            Allele(locus=cls.cre, symbol="0", is_wild_type=True), Allele(locus=cls.cre, symbol="Tg"),
        ])
        cls.b6 = Strain.objects.create(lab=cls.lab, name="C57BL/6J", is_inbred=True)
        cls.line = Strain.objects.create(lab=cls.lab, name="Dele1 fl; Cre", background="C57BL/6J")
        cls.line.loci.add(cls.dele1, cls.cre)

    def ago(self, days):
        return self.today - timedelta(days=days)

    def founder(self, sex, genotypes, age=120, strain=None, generation="N6"):
        return services.add_mouse(self.lab, sex=sex, dob=self.ago(age), strain=strain or self.line,
                                  generation=generation, genotypes=genotypes)

    def pair(self, setup_days_ago=50, sire_gt=None, dam_gt=None):
        sire = self.founder("M", sire_gt or {"Dele1": "fl/fl", "Cre": "Tg/0"})
        dam = self.founder("F", dam_gt or {"Dele1": "fl/fl", "Cre": "0/0"})
        mating = services.setup_mating(self.lab, sire=sire, dams=[dam], setup_date=self.ago(setup_days_ago))
        return sire, dam, mating


class BreedingCycleTests(ColonyTestCase):
    def test_mating_litter_wean_cycle(self):
        sire, dam, mating = self.pair()
        self.assertEqual(mating.kind, "pair")
        dam.refresh_from_db()
        self.assertEqual(dam.cage_id, mating.cage_id)

        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=9, born_alive=8)
        self.assertEqual(litter.dam, dam)

        pups = services.wean_litter(litter, males=6, females=2)
        self.assertEqual(len(pups), 8)
        self.assertEqual(len({p.cage_id for p in pups if p.sex == "M"}), 2)  # 6 males at max 5 -> 3 + 3
        pup = pups[0]
        self.assertEqual((pup.sire, pup.dam, pup.generation), (sire, dam, "N6F1"))
        genotypes = {g.locus.symbol: g for g in pup.genotypes.select_related("locus")}
        self.assertEqual((genotypes["Dele1"].value, genotypes["Dele1"].status), ("fl/fl", Genotype.Status.INFERRED))
        self.assertEqual(genotypes["Cre"].status, Genotype.Status.PENDING)
        litter.refresh_from_db()
        self.assertEqual(litter.status, Litter.Status.WEANED)

    def test_impossible_genotype_is_flagged(self):
        _, _, mating = self.pair()
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=2)
        pup = services.wean_litter(litter, males=1, females=1)[0]
        services.record_genotype(pup, "Cre", "Tg/0")
        self.assertFalse(Event.objects.filter(kind="genotype.inconsistent").exists())
        services.record_genotype(pup, "Dele1", "fl/+")  # fl/fl x fl/fl cannot produce fl/+
        self.assertTrue(Event.objects.filter(kind="genotype.inconsistent", mouse=pup).exists())

    def test_backcross_to_inbred_infers_genotypes_and_generation(self):
        b6 = self.founder("M", {}, strain=self.b6, generation="")
        dam = self.founder("F", {"Dele1": "fl/fl", "Cre": "0/0"})
        mating = services.setup_mating(self.lab, sire=b6, dams=[dam], setup_date=self.ago(50))
        self.assertEqual(mating.strain_produced, self.line)  # the engineered parent's line, not B6J
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=4)
        pup = services.wean_litter(litter, males=2, females=2)[0]
        self.assertEqual(pup.generation, "N7")
        self.assertEqual(pup.genotype_map(), {"Dele1": "fl/+", "Cre": "0/0"})

    def test_invariants(self):
        sire = self.founder("M", {"Dele1": "fl/fl", "Cre": "0/0"})
        dam = self.founder("F", {"Dele1": "fl/fl", "Cre": "0/0"})
        young = self.founder("F", {"Dele1": "fl/fl", "Cre": "0/0"}, age=30)
        with self.assertRaises(services.ColonyError):
            services.setup_mating(self.lab, sire=sire, dams=[young])  # too young to breed
        with self.assertRaises(services.ColonyError):
            services.setup_mating(self.lab, sire=dam, dams=[sire])  # sexes swapped
        services.setup_mating(self.lab, sire=sire, dams=[dam])
        with self.assertRaises(services.ColonyError):
            services.setup_mating(self.lab, sire=sire, dams=[young])  # sire already breeding
        with self.assertRaises(services.ColonyError):
            services.record_genotype(dam, "Dele1", "fl/ko")  # allele not defined for the locus

    def test_cage_capacity(self):
        cage = services.create_cage(self.lab)
        mice = [self.founder("F", {}, strain=self.b6, generation="") for _ in range(6)]
        for mouse in mice[:5]:
            services.move_mouse(mouse, cage)
        with self.assertRaises(services.ColonyError):
            services.move_mouse(mice[5], cage)

    def test_other_labs_records_are_refused(self):
        other = Lab.objects.create(name="Other Lab")
        foreign_strain = Strain.objects.create(lab=other, name="Theirs")
        with self.assertRaises(services.ColonyError):
            services.add_mouse(self.lab, sex="F", strain=foreign_strain)


class RuleTests(ColonyTestCase):
    def test_wean_task_escalates_then_closes_itself(self):
        _, _, mating = self.pair(setup_days_ago=60, sire_gt={"Dele1": "fl/fl", "Cre": "0/0"})
        litter = services.record_litter(mating, birth_date=self.ago(25), born_total=6)
        run_rules(self.lab)
        task = Task.objects.get(rule="wean", status=Task.Status.OPEN)
        self.assertEqual(task.priority, Task.Priority.HIGH)
        run_rules(self.lab, today=self.today + timedelta(days=5))  # P30: past the P28 limit
        task.refresh_from_db()
        self.assertEqual(task.priority, Task.Priority.URGENT)
        services.wean_litter(litter, males=3, females=3)
        run_rules(self.lab)
        task.refresh_from_db()
        self.assertEqual((task.status, task.auto_resolved), (Task.Status.DONE, True))

    def test_overlap_idle_and_empty_cage_rules(self):
        _, _, mating = self.pair(setup_days_ago=60)
        services.record_litter(mating, birth_date=self.ago(24), born_total=6)
        services.record_litter(mating, birth_date=self.ago(1), born_total=7)
        self.pair(setup_days_ago=70)  # never delivers
        services.create_cage(self.lab)  # opened, never used
        run_rules(self.lab)
        open_rules = set(Task.objects.filter(status=Task.Status.OPEN).values_list("rule", flat=True))
        self.assertTrue({"overlap", "idle", "empty", "wean"} <= open_rules, open_rules)

    def test_dismissed_task_stays_quiet_while_snoozed(self):
        services.create_cage(self.lab)
        run_rules(self.lab)
        task = Task.objects.get(rule="empty", status=Task.Status.OPEN)
        services.dismiss_task(task, snooze_days=7)
        run_rules(self.lab)
        self.assertFalse(Task.objects.filter(rule="empty", status=Task.Status.OPEN).exists())


class CensusTests(ColonyTestCase):
    def test_cage_days_by_cost_center(self):
        cage = services.create_cage(self.lab, opened_on=self.ago(10), cost_center="GRANT-1")
        services.close_cage(cage, on=self.ago(5))
        report = cage_census(self.lab, self.ago(30), self.today)
        self.assertEqual(report["by_cost_center"]["GRANT-1"]["cage_days"], 6)


class ExtensionTests(ColonyTestCase):
    def test_subscribers_run_after_commit(self):
        seen = []
        handler = events.subscribe("cage.opened")(lambda event: seen.append(event.kind))
        try:
            with self.captureOnCommitCallbacks(execute=True):
                services.create_cage(self.lab)
            self.assertEqual(seen, ["cage.opened"])
        finally:
            events.unsubscribe(handler)

    def test_custom_fields_are_validated(self):
        CustomField.objects.create(lab=self.lab, target="mouse", key="coat", label="Coat", type="choice",
                                   options=["black", "albino"])
        mouse = services.add_mouse(self.lab, sex="F", extra={"coat": "black"})
        self.assertEqual(mouse.extra, {"coat": "black"})
        with self.assertRaises(services.ColonyError):
            services.add_mouse(self.lab, sex="F", extra={"coat": "purple"})
        with self.assertRaises(services.ColonyError):
            services.add_mouse(self.lab, sex="F", extra={"unknown": 1})

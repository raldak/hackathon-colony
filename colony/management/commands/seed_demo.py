"""
python manage.py seed_demo [--user USERNAME]

Builds a small conditional-knockout colony (floxed x CreER) at different stages so
every built-in rule has something to say. All of it goes through colony.services,
so the event log and tasks look exactly as they would in real use.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from colony import services
from colony.models import Allele, CustomField, Event, Lab, Locus, Membership, Protocol, Rack, Room, Strain, Task
from colony.rules import run_rules
from colony_core import genetics


class Command(BaseCommand):
    help = "Create a demo lab with a floxed x CreER breeding scheme at various stages."

    def add_arguments(self, parser):
        parser.add_argument("--user", help="existing username to make admin of the demo lab")

    @transaction.atomic
    def handle(self, *args, **options):
        if Lab.objects.filter(name="Demo Lab").exists():
            raise CommandError("Demo Lab already exists")
        today = timezone.localdate()

        def ago(n):
            return today - timedelta(days=n)

        lab = Lab.objects.create(name="Demo Lab", id_prefix="DL")
        if options["user"]:
            user = get_user_model().objects.get(username=options["user"])
            Membership.objects.create(user=user, lab=lab, role=Membership.Role.ADMIN)
        room, _ = Room.objects.get_or_create(name="Demo Room 1", defaults={"per_diem_rate": "1.10"})
        rack, _ = Rack.objects.get_or_create(room=room, name="R1")
        protocol = Protocol.objects.create(lab=lab, number="DEMO-001", title="Demo breeding protocol",
                                           approved_on=ago(1050), expires_on=today + timedelta(days=45),
                                           animal_limit=60)
        CustomField.objects.create(lab=lab, target="mouse", key="coat_color", label="Coat color",
                                   type="choice", options=["black", "agouti", "albino"])

        dele1 = Locus.objects.create(lab=lab, symbol="Dele1")
        Allele.objects.create(locus=dele1, symbol="+", is_wild_type=True)
        Allele.objects.create(locus=dele1, symbol="fl", name="floxed (demo allele)")
        cre = Locus.objects.create(lab=lab, symbol="Tg(CAG-cre/Esr1*)5Amc", label="CreER")
        Allele.objects.create(locus=cre, symbol="0", is_wild_type=True, name="no transgene")
        Allele.objects.create(locus=cre, symbol="Tg", name="CAG-CreER transgene")

        b6 = Strain.objects.create(lab=lab, name="C57BL/6J", is_inbred=True, source_id="JAX 000664")
        flox = Strain.objects.create(lab=lab, name="B6-Dele1 fl (demo)", common_name="Dele1 flox",
                                     background="C57BL/6J")
        flox.loci.add(dele1)
        iko = Strain.objects.create(lab=lab, name="Dele1 fl/fl; CAG-CreER (demo)", common_name="Dele1 iKO",
                                    background="C57BL/6J")
        iko.loci.add(dele1, cre)

        cage_kw = {"rack": rack, "protocol": protocol, "cost_center": "DEMO-FUND"}
        hold_m, hold_f1, hold_f2, hold_b6 = (services.create_cage(lab, opened_on=ago(130), **cage_kw)
                                             for _ in range(4))
        founder = {"strain": iko, "generation": "N6", "protocol": protocol, "source": "demo founder"}
        sires = [services.add_mouse(lab, sex="M", dob=ago(130), cage=hold_m,
                                    genotypes={"Dele1": "fl/fl", cre.symbol: "Tg/0"}, **founder) for _ in range(2)]
        founder["strain"] = flox
        dams = [services.add_mouse(lab, sex="F", dob=ago(255 if i == 0 else 125), cage=hold_f1 if i < 3 else hold_f2,
                                   genotypes={"Dele1": "fl/fl", cre.symbol: "0/0"}, **founder) for i in range(5)]
        b6_male = services.add_mouse(lab, sex="M", dob=ago(100), strain=b6, cage=hold_b6, protocol=protocol,
                                     source="JAX")

        # trio set up 75 d ago that never delivered -> "idle" alert
        services.setup_mating(lab, sire=sires[1], dams=dams[1:3], setup_date=ago(75), purpose="expansion")
        # experimental pair: one weaned litter, one due to wean, one newborn -> overlap alert
        m1 = services.setup_mating(lab, sire=sires[0], dams=[dams[0]], setup_date=ago(70),
                                   purpose="experimental cohort")
        services.close_cage(hold_m, on=ago(70))
        litter_a = services.record_litter(m1, birth_date=ago(48), born_total=6, born_alive=5)
        pups = services.wean_litter(litter_a, males=2, females=3, weaned_on=ago(27))
        services.record_litter(m1, birth_date=ago(25), born_total=7)
        services.record_litter(m1, birth_date=ago(2), born_total=8)
        # backcross to purchased B6J: generation N7, genotypes inferred without PCR
        m3 = services.setup_mating(lab, sire=b6_male, dams=[dams[3]], setup_date=ago(45), strain_produced=flox,
                                   purpose="backcross")
        services.close_cage(hold_b6, on=ago(45))
        services.record_litter(m3, birth_date=ago(19), born_total=6)

        # genotyping results for litter A; the last pup comes back "fl/+", which fl/fl x fl/fl can't produce
        for pup, result in zip(pups, ["Tg/0", "0/0", "Tg/0", "0/0"]):
            services.record_genotype(pup, cre, result, sample_id=f"TAIL-{pup.uid}")
        services.record_genotype(pups[-1], dele1, "fl/+", sample_id=f"TAIL-{pups[-1].uid}")

        stats = run_rules(lab)
        self.stdout.write(self.style.SUCCESS(f"Created {lab} (id {lab.pk}). Rules: {stats}\n"))
        self.stdout.write("Open tasks:")
        for task in Task.objects.filter(lab=lab, status=Task.Status.OPEN).order_by("-priority", "due_on"):
            self.stdout.write(f"  [{task.get_priority_display():6}] {task.title}")
        for event in Event.objects.filter(lab=lab, kind="genotype.inconsistent"):
            self.stdout.write(self.style.WARNING(f"\nFlagged: {event.payload['message']}"))

        result, _ = services.predict_offspring(m1)
        p = result.probability({"Dele1": "fl/fl", cre.symbol: "Tg/0"}, sex=genetics.MALE)
        k = genetics.litters_needed(float(p), 10, lab.policy.weaned_per_litter, 0.9)
        self.stdout.write(f"\nPlanner: from {m1}, P(male, Dele1 fl/fl; CreER Tg/0) = {p}. "
                          f"For 10 such males with 90% confidence: ~{k} litters.")
        pending = m3.litters.first()
        self.stdout.write(f"Backcross litter {pending} will wean as generation N7 with Dele1 fl/+ inferred.")

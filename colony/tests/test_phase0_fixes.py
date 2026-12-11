"""Phase 0 review fixes. Written before the fixes exist: most of these fail until production code lands."""

from datetime import timedelta
from unittest import mock

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APITestCase

from colony import services
from colony.admin import GenotypeInline, MatingMemberInline, LitterInline, ObservationInline
from colony.models import (Allele, Cage, Counter, Event, Genotype, Lab, Litter, Locus, Mating, Membership,
                           Strain,
                           Mouse, Task)
from colony.rules import run_rules
from colony.services import ColonyError
from colony.tests.test_workflows import ColonyTestCase

CLEAN = {"Dele1": "fl/fl", "Cre": "0/0"}


# ── 1. pregnant-on-arrival paternity ────────────────────────────────────────

class PaternityTests(ColonyTestCase):
    def litter_at(self, days_after_setup, setup_days_ago=50, **kw):
        sire, dam, mating = self.pair(setup_days_ago=setup_days_ago, sire_gt=CLEAN, dam_gt=CLEAN)
        birth = self.ago(setup_days_ago - days_after_setup)
        return sire, dam, mating, services.record_litter(mating, birth_date=birth, born_total=4, **kw)

    def wean(self, litter):
        return services.wean_litter(litter, males=2, females=2, weaned_on=litter.birth_date + timedelta(days=21))

    def test_flag_set_at_18_days(self):
        *_, litter = self.litter_at(18)
        self.assertTrue(litter.paternity_uncertain)
        litter.refresh_from_db()
        self.assertTrue(litter.paternity_uncertain)

    def test_flag_clear_at_19_days(self):
        *_, litter = self.litter_at(19)
        self.assertFalse(litter.paternity_uncertain)

    def test_flag_follows_lab_policy_gestation(self):
        self.lab.config = {"policy": {"gestation_days": 21}}
        self.lab.save()
        *_, litter = self.litter_at(20)
        self.assertTrue(litter.paternity_uncertain)

    def test_wean_uncertain_litter_leaves_sire_and_genotypes_open(self):
        sire, dam, mating, litter = self.litter_at(18)
        pups = self.wean(litter)
        self.assertEqual(len(pups), 4)
        for pup in pups:
            pup.refresh_from_db()
            self.assertIsNone(pup.sire)
            self.assertEqual(pup.dam, dam)
            self.assertEqual(pup.generation, "")
            rows = list(pup.genotypes.all())
            self.assertEqual({r.locus.symbol for r in rows}, {"Dele1", "Cre"})
            self.assertEqual({r.status for r in rows}, {Genotype.Status.PENDING})
            self.assertEqual({r.value for r in rows}, {""})

    def test_wean_uncertain_litter_notes_paternity(self):
        *_, litter = self.litter_at(18)
        self.wean(litter)
        event = Event.objects.get(kind="litter.weaned", litter=litter)
        self.assertTrue(any("paternity" in n.lower() for n in event.payload["notes"]), event.payload["notes"])

    def test_certain_litter_still_infers(self):
        *_, litter = self.litter_at(19)
        pup = self.wean(litter)[0]
        self.assertIsNotNone(pup.sire)
        self.assertEqual(pup.genotype_map()["Dele1"], "fl/fl")

    def test_confirm_paternity_clears_flag_and_emits_event(self):
        sire, _, _, litter = self.litter_at(18)
        services.confirm_paternity(litter, sire=sire, actor=None)
        litter.refresh_from_db()
        self.assertFalse(litter.paternity_uncertain)
        self.assertTrue(Event.objects.filter(kind="litter.paternity_confirmed", litter=litter).exists())

    def test_wean_after_confirmation_sets_sire_and_infers(self):
        sire, _, _, litter = self.litter_at(18)
        services.confirm_paternity(litter, sire=sire, actor=None)
        litter.refresh_from_db()
        pups = self.wean(litter)
        for pup in pups:
            self.assertEqual(pup.sire, sire)
        row = pups[0].genotypes.get(locus=self.dele1)
        self.assertEqual((row.value, row.status), ("fl/fl", Genotype.Status.INFERRED))

    def test_confirm_requires_flag(self):
        sire, _, _, litter = self.litter_at(19)
        with self.assertRaises(ColonyError):
            services.confirm_paternity(litter, sire=sire, actor=None)

    def test_confirm_requires_nursing(self):
        sire, _, _, litter = self.litter_at(18)
        self.wean(litter)
        litter.refresh_from_db()
        self.assertTrue(litter.paternity_uncertain)
        with self.assertRaises(ColonyError):
            services.confirm_paternity(litter, sire=sire, actor=None)

    def test_confirm_requires_sire_of_that_mating(self):
        _, _, _, litter = self.litter_at(18)
        stranger = self.founder("M", CLEAN)
        with self.assertRaises(ColonyError):
            services.confirm_paternity(litter, sire=stranger, actor=None)
        litter.refresh_from_db()
        self.assertTrue(litter.paternity_uncertain)

    def test_confirm_refuses_a_dam_as_sire(self):
        _, dam, _, litter = self.litter_at(18)
        with self.assertRaises(ColonyError):
            services.confirm_paternity(litter, sire=dam, actor=None)


# ── 2. stale-object double submits ──────────────────────────────────────────

class StaleObjectTests(ColonyTestCase):
    def test_wean_twice_with_stale_copy(self):
        _, _, mating = self.pair()
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=6)
        a, b = Litter.objects.get(pk=litter.pk), Litter.objects.get(pk=litter.pk)
        services.wean_litter(a, males=3, females=3)
        with self.assertRaises(ColonyError):
            services.wean_litter(b, males=3, females=3)
        self.assertEqual(Mouse.objects.filter(litter=litter).count(), 6)
        self.assertEqual(Event.objects.filter(kind="litter.weaned", litter=litter).count(), 1)

    def test_lost_after_wean_with_stale_copy(self):
        _, _, mating = self.pair()
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=4)
        a, b = Litter.objects.get(pk=litter.pk), Litter.objects.get(pk=litter.pk)
        services.wean_litter(a, males=2, females=2)
        with self.assertRaises(ColonyError):
            services.mark_litter_lost(b, reason="late")
        litter.refresh_from_db()
        self.assertEqual(litter.status, Litter.Status.WEANED)
        self.assertFalse(Event.objects.filter(kind="litter.lost", litter=litter).exists())

    def test_record_exit_twice(self):
        mouse = self.founder("M", {})
        a, b = Mouse.objects.get(pk=mouse.pk), Mouse.objects.get(pk=mouse.pk)
        services.record_exit(a, status="euthanized")
        with self.assertRaises(ColonyError):
            services.record_exit(b, status="dead")
        mouse.refresh_from_db()
        self.assertEqual(mouse.status, "euthanized")
        self.assertEqual(Event.objects.filter(kind="mouse.exited", mouse=mouse).count(), 1)

    def test_end_mating_twice(self):
        *_, mating = self.pair()
        a, b = Mating.objects.get(pk=mating.pk), Mating.objects.get(pk=mating.pk)
        services.end_mating(a)
        with self.assertRaises(ColonyError):
            services.end_mating(b)
        self.assertEqual(Event.objects.filter(kind="mating.ended", mating=mating).count(), 1)

    def test_close_cage_twice(self):
        cage = services.create_cage(self.lab)
        a, b = Cage.objects.get(pk=cage.pk), Cage.objects.get(pk=cage.pk)
        services.close_cage(a)
        with self.assertRaises(ColonyError):
            services.close_cage(b)
        self.assertEqual(Event.objects.filter(kind="cage.closed", cage=cage).count(), 1)


# ── 3. admin cannot delete; genotypes read-only ─────────────────────────────

class AdminTests(ColonyTestCase):
    def request(self):
        su = get_user_model().objects.create_superuser("root", password="not-a-real-pass-1")
        request = RequestFactory().get("/admin/")
        request.user = su
        return request

    def test_no_delete_permission_for_superuser(self):
        request = self.request()
        for model in (Mouse, Mating, Litter, Lab, Cage):
            with self.subTest(model=model.__name__):
                self.assertFalse(admin.site._registry[model].has_delete_permission(request))

    def test_genotype_inline_is_read_only(self):
        request = self.request()
        inline = GenotypeInline(Mouse, admin.site)
        self.assertFalse(inline.has_add_permission(request, obj=None))
        self.assertFalse(inline.can_delete)
        readonly = set(inline.get_readonly_fields(request))
        self.assertTrue(set(inline.fields) <= readonly, set(inline.fields) - readonly)

    def test_mouse_admin_uses_the_read_only_genotype_inline(self):
        inlines = admin.site._registry[Mouse].inlines
        self.assertIn(GenotypeInline, inlines)

    def test_mating_and_observation_inlines_cannot_delete(self):
        self.assertIn(MatingMemberInline, admin.site._registry[Mating].inlines)
        self.assertIn(LitterInline, admin.site._registry[Mating].inlines)
        for inline in (MatingMemberInline, LitterInline, ObservationInline):
            with self.subTest(inline=inline.__name__):
                self.assertFalse(inline.can_delete)

    def test_lab_with_a_mouse_is_protected(self):
        lab = Lab.objects.create(name="Mouse Lab", id_prefix="Z")
        services.add_mouse(lab, sex="F")  # no strain or cage, so only the Lab FK could block deletion
        with self.assertRaises(ProtectedError):
            lab.delete()

    def test_lab_with_only_an_event_is_protected(self):
        lab = Lab.objects.create(name="Eventful Lab")
        Event.objects.create(lab=lab, kind="record.edited")
        with self.assertRaises(ProtectedError):
            lab.delete()


# ── 4. API edits cannot invalidate genotypes ────────────────────────────────

class ApiGuardTests(ColonyTestCase, APITestCase):
    def setUp(self):
        users = get_user_model()
        self.manager = users.objects.create_user("boss", password="not-a-real-pass-1")
        self.member = users.objects.create_user("tech", password="not-a-real-pass-1")
        Membership.objects.create(user=self.manager, lab=self.lab, role="manager")
        Membership.objects.create(user=self.member, lab=self.lab, role="member")
        self.lab_b = Lab.objects.create(name="Lab B")
        self.locus_b = Locus.objects.create(lab=self.lab_b, symbol="Other")

    def patch(self, url, data, user=None):
        self.client.force_authenticate(user or self.manager)
        return self.client.patch(url, data, format="json")

    # mice
    def test_sex_change_blocked_with_resolved_genotype(self):
        mouse = self.founder("M", {"Dele1": "fl/fl"})
        r = self.patch(f"/api/mice/{mouse.pk}/", {"sex": "F"})
        self.assertEqual(r.status_code, 400, r.content)
        mouse.refresh_from_db()
        self.assertEqual(mouse.sex, "M")

    def test_sex_change_blocked_for_breeder(self):
        _, dam, _ = self.pair()
        Genotype.objects.filter(mouse=dam).delete()
        r = self.patch(f"/api/mice/{dam.pk}/", {"sex": "M"})
        self.assertEqual(r.status_code, 400, r.content)
        dam.refresh_from_db()
        self.assertEqual(dam.sex, "F")

    def test_sex_change_allowed_on_fresh_founder(self):
        mouse = self.founder("M", {})
        r = self.patch(f"/api/mice/{mouse.pk}/", {"sex": "F"})
        self.assertEqual(r.status_code, 200, r.content)
        mouse.refresh_from_db()
        self.assertEqual(mouse.sex, "F")

    def test_dob_change_blocked_for_weaned_pup(self):
        _, _, mating = self.pair()
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=2)
        pup = services.wean_litter(litter, males=1, females=1)[0]
        r = self.patch(f"/api/mice/{pup.pk}/", {"dob": self.ago(10).isoformat()})
        self.assertEqual(r.status_code, 400, r.content)
        pup.refresh_from_db()
        self.assertEqual(pup.dob, litter.birth_date)

    def test_dob_change_allowed_for_founder(self):
        mouse = self.founder("M", {})
        new = self.ago(130)
        r = self.patch(f"/api/mice/{mouse.pk}/", {"dob": new.isoformat()})
        self.assertEqual(r.status_code, 200, r.content)
        mouse.refresh_from_db()
        self.assertEqual(mouse.dob, new)

    # loci
    def test_inheritance_change_blocked_when_genotypes_exist(self):
        self.founder("M", {"Dele1": "fl/fl"})
        r = self.patch(f"/api/loci/{self.dele1.pk}/", {"inheritance": "x_linked"})
        self.assertEqual(r.status_code, 400, r.content)
        self.dele1.refresh_from_db()
        self.assertEqual(self.dele1.inheritance, "autosomal")

    def test_inheritance_change_blocked_by_pending_rows_too(self):
        _, _, mating = self.pair(sire_gt=CLEAN)
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=1)
        services.wean_litter(litter, males=1, females=0)  # Cre row exists (pending or inferred)
        r = self.patch(f"/api/loci/{self.cre.pk}/", {"inheritance": "x_linked"})
        self.assertEqual(r.status_code, 400, r.content)

    def test_inheritance_change_allowed_when_no_genotypes(self):
        r = self.patch(f"/api/loci/{self.cre.pk}/", {"inheritance": "x_linked"})
        self.assertEqual(r.status_code, 200, r.content)
        self.cre.refresh_from_db()
        self.assertEqual(self.cre.inheritance, "x_linked")

    def test_member_cannot_patch_locus(self):
        r = self.patch(f"/api/loci/{self.cre.pk}/", {"label": "x"}, user=self.member)
        self.assertEqual(r.status_code, 403)

    # alleles
    def test_allele_locus_change_always_blocked(self):
        allele = Allele.objects.get(locus=self.cre, symbol="Tg")
        for target in (self.dele1, self.locus_b):
            with self.subTest(target=target.symbol):
                r = self.patch(f"/api/alleles/{allele.pk}/", {"locus": target.pk})
                self.assertEqual(r.status_code, 400, r.content)
                allele.refresh_from_db()
                self.assertEqual(allele.locus_id, self.cre.pk)

    def test_allele_symbol_change_blocked_with_resolved_genotype(self):
        self.founder("M", {"Dele1": "fl/fl"})
        allele = Allele.objects.get(locus=self.dele1, symbol="fl")
        r = self.patch(f"/api/alleles/{allele.pk}/", {"symbol": "flox"})
        self.assertEqual(r.status_code, 400, r.content)
        allele.refresh_from_db()
        self.assertEqual(allele.symbol, "fl")

    def test_allele_symbol_change_allowed_without_resolved_genotype(self):
        allele = Allele.objects.get(locus=self.cre, symbol="Tg")
        r = self.patch(f"/api/alleles/{allele.pk}/", {"symbol": "Tg2"})
        self.assertEqual(r.status_code, 200, r.content)

    def test_allele_name_change_allowed(self):
        self.founder("M", {"Dele1": "fl/fl"})
        allele = Allele.objects.get(locus=self.dele1, symbol="fl")
        r = self.patch(f"/api/alleles/{allele.pk}/", {"name": "floxed"})
        self.assertEqual(r.status_code, 200, r.content)
        allele.refresh_from_db()
        self.assertEqual(allele.name, "floxed")

    def test_allele_delete_blocked_with_resolved_genotype(self):
        self.founder("M", {"Dele1": "fl/fl"})
        allele = Allele.objects.get(locus=self.dele1, symbol="fl")
        self.client.force_authenticate(self.manager)
        r = self.client.delete(f"/api/alleles/{allele.pk}/")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertTrue(Allele.objects.filter(pk=allele.pk).exists())


# ── 5. record_litter validation ─────────────────────────────────────────────

class RecordLitterValidationTests(ColonyTestCase):
    def pair(self, setup_days_ago=50, **kw):
        sire = self.founder("M", CLEAN, age=setup_days_ago + 100)
        dam = self.founder("F", CLEAN, age=setup_days_ago + 100)
        return sire, dam, services.setup_mating(self.lab, sire=sire, dams=[dam],
                                                setup_date=self.ago(setup_days_ago))

    def test_future_birth_date_refused(self):
        _, _, mating = self.pair(setup_days_ago=50)
        with self.assertRaises(ColonyError):
            services.record_litter(mating, birth_date=self.today + timedelta(days=1), born_total=3)
        self.assertFalse(Litter.objects.exists())

    def test_birth_today_is_allowed(self):
        _, _, mating = self.pair(setup_days_ago=50)
        services.record_litter(mating, birth_date=self.today, born_total=3)

    def test_second_litter_inside_gestation_refused(self):
        _, _, mating = self.pair(setup_days_ago=100)
        services.record_litter(mating, birth_date=self.ago(60), born_total=3)
        with self.assertRaises(ColonyError):
            services.record_litter(mating, birth_date=self.ago(60) + timedelta(days=18), born_total=3)
        self.assertEqual(Litter.objects.count(), 1)

    def test_second_litter_exactly_gestation_days_later_ok(self):
        _, _, mating = self.pair(setup_days_ago=100)
        services.record_litter(mating, birth_date=self.ago(60), born_total=3)
        services.record_litter(mating, birth_date=self.ago(60) + timedelta(days=19), born_total=3)
        self.assertEqual(Litter.objects.count(), 2)

    def test_born_alive_equal_to_total_and_zero_ok(self):
        _, _, mating = self.pair(setup_days_ago=100)
        self.assertEqual(services.record_litter(mating, birth_date=self.ago(60), born_total=4,
                                                born_alive=4).born_alive, 4)
        self.assertEqual(services.record_litter(mating, birth_date=self.ago(30), born_total=0).born_alive, 0)


# ── 6. genotype event carries the previous value ────────────────────────────

class GenotypeEventTests(ColonyTestCase):
    def test_previous_is_none_then_prior_value(self):
        mouse = self.founder("M", {})
        services.record_genotype(mouse, "Dele1", "fl/+")
        services.record_genotype(mouse, "Dele1", "fl/fl")
        first, second = Event.objects.filter(kind="mouse.genotyped", mouse=mouse).order_by("id")
        self.assertIn("previous", first.payload)
        self.assertIsNone(first.payload["previous"])
        self.assertEqual(second.payload["previous"], {"value": "fl/+", "status": "confirmed"})
        self.assertEqual(second.payload["genotype"], "fl/fl")

    def test_previous_reports_pending_row(self):
        _, _, mating = self.pair()
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=1)
        pup = services.wean_litter(litter, males=1, females=0)[0]
        services.record_genotype(pup, "Cre", "Tg/0")
        event = Event.objects.get(kind="mouse.genotyped", mouse=pup)
        self.assertEqual(event.payload["previous"], {"value": "", "status": "pending"})


# ── 7. next_id ──────────────────────────────────────────────────────────────

class NextIdTests(ColonyTestCase):
    def test_sequence_starts_at_one(self):
        self.assertFalse(Counter.objects.filter(lab=self.lab, key="widget").exists())
        self.assertEqual(services.next_id(self.lab, "widget", "W-"), "W-00001")
        self.assertEqual(services.next_id(self.lab, "widget", "W-"), "W-00002")
        self.assertEqual(Counter.objects.get(lab=self.lab, key="widget").value, 2)

    def test_lost_race_on_counter_creation(self):
        """Another transaction created the Counter between our failed lookup and our create."""
        Counter.objects.create(lab=self.lab, key="race", value=5)
        real = Counter.objects.select_for_update
        gets = []

        class MissOnce:
            def __init__(self):
                self.qs = real()

            def get(self, **kw):
                gets.append(kw)
                if len(gets) == 1:
                    raise Counter.DoesNotExist
                return self.qs.get(**kw)

            def __getattr__(self, name):
                return getattr(self.qs, name)

        with mock.patch.object(Counter.objects, "select_for_update", side_effect=lambda: MissOnce()):
            with transaction.atomic():
                self.assertEqual(services.next_id(self.lab, "race", "R-"), "R-00006")
                self.assertTrue(Counter.objects.filter(lab=self.lab).exists())  # outer atomic still usable
        self.assertEqual(len(gets), 2)  # lookup missed, then re-read after the failed create
        self.assertEqual(Counter.objects.get(lab=self.lab, key="race").value, 6)


# ── 8. Task ordering ────────────────────────────────────────────────────────

class TaskOrderingTests(ColonyTestCase):
    def test_ordering_ends_with_unique_tiebreaker(self):
        self.assertIn(Task._meta.ordering[-1], ("pk", "id", "-pk", "-id"))


# ── 9. DB constraints ───────────────────────────────────────────────────────

class ConstraintTests(ColonyTestCase):
    def test_weaned_count_cannot_exceed_born_alive(self):
        _, _, mating = self.pair()
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=5, born_alive=4)
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                Litter.objects.filter(pk=litter.pk).update(weaned_count=5)
        Litter.objects.filter(pk=litter.pk).update(weaned_count=4)  # equal is fine

    def test_mating_end_before_setup_refused(self):
        *_, mating = self.pair()
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                Mating.objects.filter(pk=mating.pk).update(end_date=mating.setup_date - timedelta(days=1))
        Mating.objects.filter(pk=mating.pk).update(end_date=mating.setup_date)  # same day is fine


# ── 10. genotype task pluralization ─────────────────────────────────────────

class GenotypeTaskTitleTests(ColonyTestCase):
    def title(self, males, females):
        _, _, mating = self.pair()  # Cre Tg/0 sire: Cre stays pending
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=males + females)
        services.wean_litter(litter, males=males, females=females)
        run_rules(self.lab)
        return Task.objects.get(rule="genotype", status=Task.Status.OPEN).title

    def test_singular(self):
        title = self.title(1, 0)
        self.assertIn("1 mouse ", title)
        self.assertNotIn("1 mice", title)

    def test_plural(self):
        self.assertIn("2 mice", self.title(1, 1))


# ── 8. review follow-ups ────────────────────────────────────────────────────

class ReviewFollowUpServiceTests(ColonyTestCase):
    def test_end_mating_before_setup_raises_colony_error(self):
        # Pre-fix, end_mating had no date check, so the DB CheckConstraint mating_ends_after_setup
        # surfaced as IntegrityError instead of ColonyError.
        _, _, mating = self.pair(setup_days_ago=10)
        with self.assertRaises(ColonyError):
            services.end_mating(mating, on=mating.setup_date - timedelta(days=1))
        mating.refresh_from_db()
        self.assertEqual(mating.status, Mating.Status.ACTIVE)
        self.assertIsNone(mating.end_date)

    def test_end_mating_on_setup_date_ok(self):
        _, _, mating = self.pair(setup_days_ago=10)
        services.end_mating(mating, on=mating.setup_date)
        mating.refresh_from_db()
        self.assertEqual(mating.status, Mating.Status.ENDED)

    def test_uncertain_litter_gets_pending_row_at_parent_only_locus(self):
        # Pre-fix, wean_litter only used strain loci (plus prediction symbols, empty when paternity is
        # unknown), so a locus carried only by the parents' rows got no pending row and no task.
        gfp = Locus.objects.create(lab=self.lab, symbol="Gfp")
        Allele.objects.bulk_create([Allele(locus=gfp, symbol="+", is_wild_type=True), Allele(locus=gfp, symbol="Tg")])
        other = Strain.objects.create(lab=self.lab, name="Plain line")
        sire = self.founder("M", CLEAN, age=150)
        dam = self.founder("F", {**CLEAN, "Gfp": "Tg/+"}, age=150)
        mating = services.setup_mating(self.lab, sire=sire, dams=[dam], setup_date=self.ago(50),
                                       strain_produced=other)
        litter = services.record_litter(mating, birth_date=self.ago(50 - 18), born_total=3)
        self.assertTrue(litter.paternity_uncertain)
        pups = services.wean_litter(litter, males=2, females=1,
                                    weaned_on=litter.birth_date + timedelta(days=21))
        self.assertEqual(len(pups), 3)
        for pup in pups:
            row = pup.genotypes.get(locus=gfp)
            self.assertEqual(row.status, Genotype.Status.PENDING)
        run_rules(self.lab)
        self.assertTrue(Task.objects.filter(lab=self.lab, rule="genotype", status=Task.Status.OPEN).exists())

    def test_inconsistent_message_mentions_different_father_when_uncertain(self):
        sire = self.founder("M", CLEAN, age=150)
        dam = self.founder("F", CLEAN, age=150)
        mating = services.setup_mating(self.lab, sire=sire, dams=[dam], setup_date=self.ago(50))
        litter = services.record_litter(mating, birth_date=self.ago(32), born_total=2)
        pup = services.wean_litter(litter, males=1, females=1, weaned_on=self.ago(11))[0]
        services.record_genotype(pup, "Dele1", "+/+")  # fl/fl x fl/fl cannot give +/+
        event = Event.objects.get(kind="genotype.inconsistent", mouse=pup)
        self.assertIn("different father", event.payload["message"])

    def test_inconsistent_message_swapped_sample_for_normal_litter(self):
        sire, dam, mating = self.pair(sire_gt=CLEAN, dam_gt=CLEAN)
        litter = services.record_litter(mating, birth_date=self.ago(22), born_total=2)
        pup = services.wean_litter(litter, males=1, females=1)[0]
        services.record_genotype(pup, "Dele1", "+/+")
        event = Event.objects.get(kind="genotype.inconsistent", mouse=pup)
        self.assertIn("swapped sample", event.payload["message"])
        self.assertNotIn("different father", event.payload["message"])

    def test_backdated_litter_within_gestation_of_existing_refused(self):
        # Pre-fix the check only looked at litters before birth_date, so an earlier-dated entry slipped through.
        sire = self.founder("M", CLEAN, age=250)
        dam = self.founder("F", CLEAN, age=250)
        mating = services.setup_mating(self.lab, sire=sire, dams=[dam], setup_date=self.ago(100))
        services.record_litter(mating, birth_date=self.ago(10), born_total=3)
        with self.assertRaises(ColonyError):
            services.record_litter(mating, birth_date=self.ago(20), born_total=3)
        self.assertEqual(Litter.objects.filter(dam=dam).count(), 1)


class ReviewFollowUpAdminTests(ColonyTestCase):
    request = AdminTests.request

    def test_litter_admin_paternity_readonly(self):
        self.assertIn("paternity_uncertain", admin.site._registry[Litter].get_readonly_fields(self.request()))

    def test_mating_litter_inline_paternity_readonly(self):
        self.assertIn("paternity_uncertain", LitterInline(Mating, admin.site).get_readonly_fields(self.request()))


class ResexPendingPupApiTests(ColonyTestCase, APITestCase):
    def setUp(self):
        self.manager = get_user_model().objects.create_user("boss2", password="not-a-real-pass-1")
        Membership.objects.create(user=self.manager, lab=self.lab, role="manager")

    patch = ApiGuardTests.patch

    def test_sex_change_allowed_for_weaned_pup_with_only_pending_genotypes(self):
        # Documents current behaviour: pending rows alone do not block re-sexing.
        sire = self.founder("M", CLEAN, age=150)
        dam = self.founder("F", CLEAN, age=150)
        mating = services.setup_mating(self.lab, sire=sire, dams=[dam], setup_date=self.ago(50))
        litter = services.record_litter(mating, birth_date=self.ago(32), born_total=1)  # uncertain: all pending
        pup = services.wean_litter(litter, males=1, females=0, weaned_on=self.ago(11))[0]
        self.assertTrue(pup.genotypes.exists())
        self.assertFalse(pup.genotypes.exclude(status=Genotype.Status.PENDING).exists())
        r = self.patch(f"/api/mice/{pup.pk}/", {"sex": "F"})
        self.assertEqual(r.status_code, 200, r.content)
        pup.refresh_from_db()
        self.assertEqual(pup.sex, "F")

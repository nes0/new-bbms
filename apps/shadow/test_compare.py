"""The shadow's records of what it would do, and the daily comparison with legacy (spec 08 §8.3)."""

import io
from datetime import date, timedelta

from django.core.management import call_command
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.access.models import AccessEvent, Device, KeyFob
from apps.billing.models import Charge
from apps.members.models import Member
from apps.payments.models import Payment

from . import compare
from .capture import Capture
from .models import ComparisonReport, MirroredRequest, ShadowJobRun

TAG = "700012D68733"  # made up
NOW = timezone.now()


def member(legacy_id, **fields):
    return Member.objects.create_user(
        f"m{legacy_id}@example.com",
        "a-good-password",
        given_name="M",
        family_name=str(legacy_id),
        legacy_id=legacy_id,
        status=fields.pop("status", Member.Status.ACTIVE),
        **fields,
    )


class CaptureTests(TestCase):
    def test_what_a_job_would_do_is_noted_before_the_rollback(self):
        kim = member(7, subscription_expires=date(2026, 12, 1))
        with transaction.atomic():
            capture = Capture()
            Charge.objects.create(member=kim, charge_date=date(2026, 12, 10), amount_pence=2500)
            Payment.objects.create(
                member=kim,
                amount_pence=2500,
                reason=Payment.Reason.SUBSCRIPTION,
                source=Payment.Source.GOCARDLESS,
                status=Payment.Status.PENDING,
            )
            Member.objects.filter(pk=kim.pk).update(status=Member.Status.SUSPENDED)
            effects = capture.collect()
            transaction.set_rollback(True)
        self.assertEqual(effects["charges"][0]["member"], 7)
        self.assertEqual(effects["charges"][0]["charge_date"], "2026-12-10")
        self.assertEqual((effects["payments"][0]["member"], effects["payments"][0]["amount_pence"]), (7, 2500))
        self.assertEqual(effects["members"], [{"member": 7, "field": "status", "old": "active", "new": "suspended"}])
        self.assertFalse(Charge.objects.exists())  # rolled back; only the note is left

    @override_settings(SHADOW_SITE=True)
    def test_the_shadows_billing_jobs_keep_a_note_of_each_run(self):
        call_command("create_charges", stdout=io.StringIO())
        run = ShadowJobRun.objects.get()
        self.assertEqual((run.job, run.run_for), ("create_charges", timezone.localdate()))
        self.assertIn("Dry run", run.summary)
        self.assertEqual(set(run.effects), {"charges", "payments", "members"})

    def test_other_sites_keep_no_notes(self):
        call_command("create_charges", "--dry-run", stdout=io.StringIO())
        self.assertFalse(ShadowJobRun.objects.exists())


class CompareTests(TestCase):
    def setUp(self):
        self.door = Device(name="Front door", device_id="main-door", role=Device.Role.ENTRY)
        self.door.generate_api_key()
        self.door.save()
        self.since, self.until = NOW - timedelta(hours=24), NOW

    def mirror(self, when, tag, status, body="{}"):
        return MirroredRequest.objects.create(
            received_at=when,
            mirrored=True,
            method="POST",
            path="/acs/activity",
            device_id="main-door",
            tag=tag,
            status=status,
            response_body=body,
        )

    def legacy_tap(self, who, fob, when, kind=AccessEvent.Kind.ENTRY, reason=""):
        AccessEvent.objects.create(member=who, fob=fob, device=self.door, kind=kind, reason=reason, occurred_at=when)

    def test_door_decisions(self):
        kim, sam = member(7), member(8)
        kim_fob = KeyFob.objects.create(member=kim, tag_id=TAG)
        sam_fob = KeyFob.objects.create(member=sam, tag_id="700012D68734")
        t = NOW - timedelta(hours=3)
        self.legacy_tap(kim, kim_fob, t)  # both let Kim in
        self.mirror(t + timedelta(seconds=2), TAG, 201)  # the door API answers 201 when it opens
        self.legacy_tap(sam, sam_fob, t + timedelta(minutes=5), AccessEvent.Kind.CHECK_IN, "not_keyholder")
        self.mirror(t + timedelta(minutes=5, seconds=1), "700012D68734", 200)  # the shadow would let Sam in
        self.legacy_tap(kim, kim_fob, t + timedelta(hours=1))  # no copy reached the shadow
        self.mirror(t + timedelta(hours=2), TAG, 403, '{"error": "no_photo"}')  # not in legacy's log
        self.mirror(t, "AB00BC610189", 404)  # an unknown fob's guess: left out

        section = compare.doors(MirroredRequest.objects.all(), self.since, self.until)
        self.assertEqual((section["matched"], section["differences"]), (1, 3))
        by_shadow = {row["shadow"]: row for row in section["rows"]}
        self.assertEqual(by_shadow["allowed"]["legacy"], "refused 402 not a keyholder")
        self.assertEqual(by_shadow["allowed"]["member"], 8)
        self.assertIn("(no copy of this request)", by_shadow)
        self.assertEqual(by_shadow["refused 403 no_photo"]["legacy"], "(not in legacy's log)")
        self.assertIn("1 copied request(s) for unknown fobs left out", " ".join(section["notes"]))

    def test_the_doors_guesses_and_a_fob_held_at_the_reader_are_one_tap_each(self):
        from apps.access.tags import card_number, full_tag

        kim = member(7, status=Member.Status.SUSPENDED)
        fob = KeyFob.objects.create(member=kim, tag_id=TAG, card_number=card_number(TAG))
        t = NOW - timedelta(hours=3)
        for tap in range(2):  # 13 guesses a second apart (each matched by card number), then the next tap
            start = t + timedelta(seconds=13 * tap)
            self.legacy_tap(kim, fob, start, AccessEvent.Kind.CHECK_IN, "not_keyholder")
            for guess in range(13):
                tag = full_tag(f"{guess:02X}", card_number(TAG))
                self.mirror(start + timedelta(seconds=guess), tag, 422, '{"error": "not_member"}')

        section = compare.doors(MirroredRequest.objects.all(), self.since, self.until)
        self.assertEqual((section["matched"], section["differences"]), (2, 0))
        self.assertIn("24 repeat copies of a tap left out", " ".join(section["notes"]))

    def run_with(self, **effects):
        return ShadowJobRun.objects.create(
            job="bill_members", run_for=timezone.localdate(), ran_at=NOW - timedelta(hours=6), effects=effects
        )

    def test_subscription_payments(self):
        kim, sam = member(7), member(8)
        run = self.run_with(
            payments=[
                {"member": 7, "reason": "subscription", "source": "balance", "amount_pence": 2500, "status": "paid"},
                {"member": 8, "reason": "subscription", "source": "balance", "amount_pence": 3000, "status": "paid"},
            ]
        )
        for who, amount in ((kim, 2500), (sam, 2000)):
            Payment.objects.create(
                member=who,
                amount_pence=amount,
                reason=Payment.Reason.SUBSCRIPTION,
                source=Payment.Source.BALANCE,
                legacy_id=who.legacy_id,
                created_at=NOW - timedelta(hours=5),
            )
        section = compare.payments([run], self.since, self.until)
        self.assertEqual((section["matched"], section["differences"]), (1, 1))
        self.assertEqual(section["rows"][0], {"member": 8, "shadow": "£30.00 (balance)", "legacy": "£20.00 (balance)"})

    def test_members_status_changes(self):
        member(7, status=Member.Status.SUSPENDED)  # legacy suspended Kim, as the shadow predicted
        member(8, status=Member.Status.LEFT)  # legacy marked Sam as left; the shadow didn't
        member(9)  # the shadow would have suspended Ash; legacy didn't
        before = {
            7: {"status": "active", "subscription_expires": None, "payment_method": ""},
            8: {"status": "suspended", "subscription_expires": None, "payment_method": ""},
            9: {"status": "active", "subscription_expires": None, "payment_method": ""},
        }
        run = self.run_with(
            members=[
                {"member": 7, "field": "status", "old": "active", "new": "suspended"},
                {"member": 9, "field": "status", "old": "active", "new": "suspended"},
            ]
        )
        section = compare.members([run], before)
        self.assertEqual((section["matched"], section["differences"]), (1, 2))
        rows = {row["member"]: row for row in section["rows"]}
        self.assertEqual((rows[8]["shadow"], rows[8]["legacy"]), ("(no change)", "left"))
        self.assertEqual((rows[9]["shadow"], rows[9]["legacy"]), ("suspended", "(no change)"))

    def test_credit_and_the_total(self):
        sections, total = compare.build(
            since=self.since,
            until=self.until,
            before={},
            mirrored=[],
            runs=[],
            credit_differences=[(7, -28)],
            members_counted=10,
        )
        credit = next(s for s in sections if s["title"].startswith("Credit"))
        self.assertEqual((credit["matched"], credit["rows"]), (9, [{"member": 7, "new minus legacy": "-0.28"}]))
        self.assertEqual(total, 1)


@override_settings(SHADOW_SITE=True)
class ReportPageTests(TestCase):
    def setUp(self):
        self.report = ComparisonReport.objects.create(
            made_at=NOW,
            covers_to=NOW,
            differences=1,
            sections=[{"title": "Credit", "matched": 9, "differences": 1, "rows": [{"member": 7}], "notes": ["n"]}],
        )

    def test_admins_see_the_reports(self):
        admin = Member.objects.create_user("ada@example.com", "a-good-password", given_name="A", family_name="L")
        Member.objects.filter(pk=admin.pk).update(is_staff=True)
        self.client.force_login(admin)
        self.assertContains(self.client.get("/shadow/reports/"), "Comparison with the live site")
        response = self.client.get(f"/shadow/reports/{self.report.pk}/")
        self.assertContains(response, "9 matched")
        self.assertContains(response, "<td>7</td>", html=True)

    @override_settings(SHADOW_SITE=False)
    def test_only_on_the_shadow_site(self):
        admin = Member.objects.create_user("ada@example.com", "a-good-password", given_name="A", family_name="L")
        Member.objects.filter(pk=admin.pk).update(is_staff=True)
        self.client.force_login(admin)
        self.assertEqual(self.client.get("/shadow/reports/").status_code, 404)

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
LONG_AGO = NOW - timedelta(days=400)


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

    @override_settings(SHADOW_SITE=True)
    def test_the_nights_jobs_build_on_each_other_but_a_run_for_another_day_changes_nothing(self):
        overdue = dict(subscription_expires=date(2026, 1, 1), payment_method="gocardless-variable", payment_day=1)
        kim, sam = member(7, **overdue), member(8, **overdue)
        call_command("check_memberships", "--date", "2026-06-01", stdout=io.StringIO())
        sam.refresh_from_db()
        self.assertEqual(sam.status, Member.Status.ACTIVE)  # rolled back
        call_command("check_memberships", stdout=io.StringIO())
        kim.refresh_from_db()
        self.assertEqual(kim.status, Member.Status.SUSPENDED)  # kept until the morning's copy replaces it
        self.assertEqual(ShadowJobRun.objects.count(), 2)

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
        kim_fob = KeyFob.objects.create(member=kim, tag_id=TAG, issued_at=LONG_AGO)
        sam_fob = KeyFob.objects.create(member=sam, tag_id="700012D68734", issued_at=LONG_AGO)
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
        fob = KeyFob.objects.create(member=kim, tag_id=TAG, card_number=card_number(TAG), issued_at=LONG_AGO)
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

    def test_a_change_legacy_made_during_the_day_is_explained_not_counted(self):
        new_fob, back = member(7), member(8)
        fob = KeyFob.objects.create(member=new_fob, tag_id=TAG, issued_at=NOW - timedelta(hours=5))  # at lunchtime
        old = KeyFob.objects.create(member=back, tag_id="700012D68734", issued_at=LONG_AGO)
        t = NOW - timedelta(hours=4)
        self.legacy_tap(new_fob, fob, t)
        self.mirror(t, TAG, 404, '{"error": "Key fob ID not found"}')  # the shadow's copy didn't have it yet
        self.legacy_tap(back, old, t + timedelta(minutes=5))
        self.mirror(t + timedelta(minutes=5), "700012D68734", 422, '{"error": "not_member"}')
        before = {8: {"status": "suspended", "subscription_expires": None, "payment_method": "stripe"}}
        after = {8: {"status": "active", "subscription_expires": None, "payment_method": "stripe"}}

        section = compare.doors(MirroredRequest.objects.all(), self.since, self.until, before, after)
        self.assertEqual((section["matched"], section["differences"], section["explained"]), (0, 0, 2))
        self.assertEqual(
            {row["member"]: row["explained"] for row in section["rows"]},
            {
                7: "fob issued in legacy during the day",
                8: "membership changed in legacy during the day (suspended → active)",
            },
        )

    def test_a_change_after_a_payment_the_shadow_cant_see_is_explained(self):
        card, unseen = member(7), member(8)
        Payment.objects.create(
            member=card, amount_pence=2500, reason=Payment.Reason.SUBSCRIPTION, source=Payment.Source.STRIPE,
            legacy_id=90, created_at=NOW - timedelta(hours=2),
        )  # fmt: skip
        before = {
            7: {"status": "suspended", "subscription_expires": "2026-11-01", "payment_method": "stripe"},
            8: {"status": "active", "subscription_expires": "2026-11-01", "payment_method": "stripe"},
        }
        after = {
            7: {"status": "active", "subscription_expires": "2026-12-01", "payment_method": "stripe"},
            8: {"status": "left", "subscription_expires": "2026-11-01", "payment_method": "stripe"},
        }
        section = compare.members([], before, after, self.since, self.until)
        self.assertEqual((section["differences"], section["explained"]), (1, 2))
        self.assertEqual(section["rows"][0]["member"], 8)  # the unexplained first
        self.assertEqual(section["rows"][1]["explained"], "paid in legacy during the day (card)")
        self.assertEqual(unseen.status, "active")

    def test_device_response_times(self):
        t = NOW - timedelta(hours=2)
        for ms in (10, 20, 30, 1500):
            MirroredRequest.objects.create(
                received_at=t, mirrored=True, method="POST", path="/acs/activity", device_id="main-door", tag=TAG,
                status=201, duration_ms=ms,
            )  # fmt: skip
        MirroredRequest.objects.create(
            received_at=t, mirrored=True, method="POST", path="/acs/node/heartbeat", device_id="main-door", status=200,
            duration_ms=40,
        )  # fmt: skip
        section = compare.response_times(MirroredRequest.objects.all(), self.since, self.until)
        self.assertEqual((section["matched"], section["differences"]), (4, 1))
        self.assertEqual(section["rows"][0]["ms"], 1500)
        self.assertIn("main-door tap: 4 answered, median 30 ms", " ".join(section["notes"]))
        self.assertIn("main-door heartbeat: 1 answered", " ".join(section["notes"]))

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
        self.assertEqual(
            section["rows"][0],
            {"member": 8, "shadow": "£30.00 (balance)", "legacy": "£20.00 (balance)", "explained": ""},
        )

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
        self.assertEqual((section["matched"], section["differences"], section["explained"]), (1, 1, 1))
        rows = {row["member"]: row for row in section["rows"]}
        self.assertEqual((rows[8]["shadow"], rows[8]["legacy"]), ("(no change)", "left"))
        self.assertIn("legacy ends a suspension the next night; here it lasts 30 days", rows[8]["explained"])
        self.assertEqual((rows[9]["shadow"], rows[9]["legacy"]), ("suspended", "(no change)"))
        self.assertEqual(rows[9]["explained"], "")

    def dd(self, who, when, charge, source=Payment.Source.GOCARDLESS, status=Payment.Status.PENDING, ref=""):
        return Payment.objects.create(
            member=who, amount_pence=2500, reason=Payment.Reason.SUBSCRIPTION, source=source, status=status,
            charge=charge, legacy_id=abs(hash((who.pk, when))) % 10**8, source_id=ref, created_at=when,
        )  # fmt: skip

    def test_known_differences_of_rule_are_labelled_not_counted(self):
        old, retried = member(7), member(8)
        member(9, payment_method="paypal")
        member(10, status=Member.Status.LEAVING)
        today = timezone.localdate()
        lapsed = Charge.objects.create(
            member=retried, kind=Charge.Kind.SUBSCRIPTION, charge_date=today - timedelta(days=35),
            amount_pence=2500, status=Charge.Status.FAILED,
        )  # fmt: skip
        self.dd(retried, NOW - timedelta(days=28), lapsed, status=Payment.Status.FAILED)
        self.dd(retried, NOW - timedelta(hours=6), lapsed, ref="PM-RETRY")  # legacy's weekly retry, last night
        self.dd(old, NOW - timedelta(hours=6), None, source=Payment.Source.GOCARDLESS_OLD, ref="PM-OLD")
        run = self.run_with(
            payments=[
                {"member": 9, "reason": "subscription", "source": "balance", "amount_pence": 2500, "status": "paid"}
            ],
            members=[
                {"member": 8, "field": "status", "old": "active", "new": "suspended"},
                {"member": 9, "field": "subscription_expires", "old": "2026-12-01", "new": "2027-01-17"},
            ],
        )
        payments = compare.payments([run], self.since, self.until)
        self.assertEqual((payments["differences"], payments["explained"]), (0, 3))
        labels = {row["member"]: row["explained"] for row in payments["rows"]}
        self.assertEqual(labels, {7: compare.OLD_STYLE, 8: compare.RETRY, 9: compare.FROM_CREDIT})

        expires = str(self.until.date())
        row = {"status": "active", "subscription_expires": "2026-12-24", "payment_method": ""}
        before = {
            7: row,
            8: {**row, "payment_method": "gocardless-variable"},
            9: {**row, "subscription_expires": "2026-12-01", "payment_method": "paypal"},
            10: {"status": "leaving", "subscription_expires": expires, "payment_method": ""},
        }
        after = {
            7: {**row, "subscription_expires": "2026-12-17"},
            8: before[8],
            9: before[9],
            10: {**before[10], "status": "left"},
        }
        section = compare.members([run], before, after, self.since, self.until)
        self.assertEqual((section["differences"], section["explained"]), (0, 4))
        labels = {row["member"]: row["explained"] for row in section["rows"]}
        self.assertEqual(
            labels, {7: compare.OLD_STYLE, 8: compare.KEPT_ACTIVE, 9: compare.FROM_CREDIT, 10: compare.LEAVING}
        )

    def test_legacy_moving_paid_until_back_after_a_failed_direct_debit_is_labelled(self):
        who = member(8, payment_method="gocardless-variable")
        failing = Charge.objects.create(
            member=who, kind=Charge.Kind.SUBSCRIPTION, charge_date=timezone.localdate() - timedelta(days=12),
            amount_pence=2500, status=Charge.Status.PROCESSING,
        )  # fmt: skip
        self.dd(who, NOW - timedelta(days=12), failing, status=Payment.Status.FAILED)
        row = {"status": "active", "subscription_expires": "2027-01-12", "payment_method": "gocardless-variable"}
        later = {**row, "subscription_expires": "2027-02-12"}
        before, after = {8: row, 9: row}, {8: {**row, "subscription_expires": "2026-12-12"}, 9: later}
        member(9, payment_method="gocardless-variable")  # moved on, not back: not this label
        section = compare.members([self.run_with()], before, after, self.since, self.until)
        labels = {r["member"]: r["explained"] for r in section["rows"]}
        self.assertEqual(labels, {8: compare.MOVED_BACK, 9: ""})

    def test_a_direct_debit_legacy_was_refused_is_labelled(self):
        """Legacy asked GoCardless, was refused (a dead mandate) and recorded nothing; the shadow's dry run took the
        payment (shadow report of 2026-12-26), and again each night while the charge stays due (2026-12-28). Not when
        legacy's charge has a payment."""
        dd = "gocardless-variable"
        refused, billed, earlier = (
            member(8, payment_method=dd),
            member(9, payment_method=dd),
            member(10, payment_method=dd),
        )
        today = self.until.date()
        Charge.objects.create(
            member=refused, kind=Charge.Kind.SUBSCRIPTION, charge_date=today, status=Charge.Status.DUE
        )
        Charge.objects.create(
            member=earlier,
            kind=Charge.Kind.SUBSCRIPTION,
            charge_date=today - timedelta(days=5),
            status=Charge.Status.DUE,
        )
        failed = Charge.objects.create(
            member=billed, kind=Charge.Kind.SUBSCRIPTION, charge_date=today, status=Charge.Status.DUE
        )
        self.dd(billed, NOW - timedelta(days=40), failed, status=Payment.Status.FAILED)
        taken = [
            {"member": n, "reason": "subscription", "source": dd, "amount_pence": 2500, "status": "pending"}
            for n in (8, 9, 10)
        ]
        later = [
            {"member": n, "field": "subscription_expires", "old": "2027-01-08", "new": "2027-01-26"} for n in (8, 9, 10)
        ]
        run = self.run_with(payments=taken, members=later)
        payments = compare.payments([run], self.since, self.until)
        labels = {row["member"]: row["explained"] for row in payments["rows"]}
        self.assertEqual(labels, {8: compare.REFUSED, 9: "", 10: compare.REFUSED})
        row = {"status": "active", "subscription_expires": "2027-01-08", "payment_method": dd}
        before = {8: row, 9: row, 10: row}
        section = compare.members([run], before, before, self.since, self.until)
        labels = {r["member"]: r["explained"] for r in section["rows"]}
        self.assertEqual(labels, {8: compare.REFUSED, 9: "", 10: compare.REFUSED})

    def test_old_style_and_retried_payments_events_are_labelled(self):
        old, retried = member(7), member(8)
        lapsed = Charge.objects.create(
            member=retried, kind=Charge.Kind.SUBSCRIPTION, charge_date=timezone.localdate() - timedelta(days=35),
            amount_pence=2500, status=Charge.Status.FAILED,
        )  # fmt: skip
        self.dd(retried, NOW - timedelta(days=28), lapsed, status=Payment.Status.FAILED)
        self.dd(retried, NOW - timedelta(hours=6), lapsed, ref="PM-RETRY")
        self.dd(old, NOW - timedelta(hours=6), None, source=Payment.Source.GOCARDLESS_OLD, ref="PM-OLD")
        events = [
            {"event": "payments created", "resource": "PM-RETRY", "outcome": "not a payment BBMS knows"},
            {"event": "payments submitted", "resource": "PM-OLD", "outcome": "an old-style subscription's payment"},
            {"event": "payments created", "resource": "PM-ELSE", "outcome": "not a payment BBMS knows"},
        ]
        run = ShadowJobRun.objects.create(
            job="gocardless_webhook", run_for=timezone.localdate(), ran_at=NOW - timedelta(hours=5),
            effects={"events": events},
        )  # fmt: skip
        section = compare.webhook_events([run], self.since, self.until)
        self.assertEqual((section["differences"], section["explained"]), (1, 2))
        labels = {row["resource"]: row["explained"] for row in section["rows"]}
        self.assertEqual(labels, {"PM-RETRY": compare.RETRY, "PM-OLD": compare.OLD_STYLE, "PM-ELSE": ""})

    def test_a_member_who_joined_on_legacys_pages_during_the_day_is_labelled(self):
        new = member(9, date_joined=NOW - timedelta(hours=12))
        self.dd(new, NOW - timedelta(hours=12), None, ref="PM-FIRST")  # their first month, taken at sign-up
        events = [
            {"event": "billing_requests fulfilled", "resource": "BRQ1", "outcome": "not a set-up BBMS started"},
            {"event": "payments created", "resource": "PM-FIRST", "outcome": "not a payment BBMS knows"},
        ]
        run = ShadowJobRun.objects.create(
            job="gocardless_webhook", run_for=timezone.localdate(), ran_at=NOW - timedelta(hours=12),
            effects={"events": events},
        )  # fmt: skip
        section = compare.webhook_events([run], self.since, self.until)
        self.assertEqual((section["differences"], section["explained"]), (0, 2))
        labels = {row["resource"]: row["explained"] for row in section["rows"]}
        self.assertEqual(labels, {"BRQ1": compare.SET_UP_ON_LEGACY, "PM-FIRST": compare.JOINED})
        payments = compare.payments([], self.since, self.until)
        self.assertEqual((payments["differences"], payments["explained"]), (0, 1))
        self.assertEqual(payments["rows"][0]["explained"], compare.JOINED)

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

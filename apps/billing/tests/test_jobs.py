"""The nightly jobs: creating charges, billing, checking memberships (spec 03 §3.3-3.6)."""

from datetime import date, timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth.models import Group
from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from apps.billing import billing, membership
from apps.billing.models import Charge
from apps.members.models import Member
from apps.payments.credit import credit_pence
from apps.payments.models import Payment
from apps.site_settings.models import SiteSettings

from .helpers import TODAY, BillingTestCase, payer, top_up


class DateTests(BillingTestCase):
    def test_add_month(self):
        self.assertEqual(membership.add_month(date(2026, 1, 31)), date(2026, 2, 28))
        self.assertEqual(membership.add_month(date(2028, 1, 31)), date(2028, 2, 29))
        self.assertEqual(membership.add_month(date(2026, 12, 15)), date(2027, 1, 15))

    def test_new_payment_day_is_today_or_the_1st(self):
        self.assertEqual(membership.payment_day_for(date(2026, 3, 28)), 28)
        self.assertEqual(membership.payment_day_for(date(2026, 3, 29)), 1)


class CreateChargesTests(BillingTestCase):
    def test_a_week_ahead_for_active_members_and_safe_to_run_twice(self):
        soon = payer(day=(TODAY + timedelta(days=3)).day)
        later = payer(day=(TODAY + timedelta(days=8)).day)
        payer(day=TODAY.day, status=Member.Status.HONORARY)
        payer(day=TODAY.day, status=Member.Status.SUSPENDED)
        payer(day=TODAY.day, status=Member.Status.LEAVING)
        self.assertEqual(billing.create_charges(TODAY), {"subscription": 1, "locker-rent": 0})
        self.assertEqual(billing.create_charges(TODAY), {"subscription": 0, "locker-rent": 0})
        charge = Charge.objects.get()
        self.assertEqual(
            (charge.member, charge.charge_date, charge.status), (soon, TODAY + timedelta(days=3), "pending")
        )
        self.assertFalse(later.charges.exists())

    def test_locker_rent_for_active_honorary_and_suspended_members(self):
        active, suspended, leaving = payer(), payer(), payer()
        honorary = payer(status=Member.Status.HONORARY)
        for who in (active, honorary, suspended, leaving):
            self.rent_locker(who)
        self.rent_locker(payer(), override=0)  # free: no charge
        Member.objects.filter(pk=suspended.pk).update(status=Member.Status.SUSPENDED)  # rent goes on (15 Dec)
        Member.objects.filter(pk=leaving.pk).update(status=Member.Status.LEAVING)  # no rent while leaving
        billing.create_charges(TODAY)
        rent = Charge.objects.filter(kind=Charge.Kind.LOCKER_RENT)
        self.assertEqual({c.member for c in rent}, {active, honorary, suspended})
        self.assertFalse(honorary.charges.filter(kind=Charge.Kind.SUBSCRIPTION).exists())


class BillCreditPayersTests(BillingTestCase):
    def setUp(self):
        super().setUp()
        self.member = payer(Member.PaymentMethod.CREDIT)
        billing.create_charges(TODAY)

    def test_paid_from_credit(self):
        top_up(self.member, 3000)
        self.assertEqual(billing.bill_members(TODAY), {"paid from credit": 1})
        charge = Charge.objects.get()
        self.assertEqual((charge.status, charge.amount_pence, charge.paid_on), ("paid", 2500, TODAY))
        self.assertEqual(credit_pence(self.member), 500)
        self.member.refresh_from_db()
        self.assertEqual(self.member.subscription_expires, date(2027, 1, 10))
        self.assertEqual(charge.payments.get().source, Payment.Source.BALANCE)
        self.assertEqual(billing.bill_members(TODAY), {})  # nothing left to bill

    def test_not_enough_credit_emails_once_and_tries_again_each_night(self):
        top_up(self.member, 1000)
        billing.bill_members(TODAY)
        billing.bill_members(TODAY + timedelta(days=1))
        self.assertEqual(Charge.objects.get().status, "due")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("couldn't be paid", mail.outbox[0].subject)
        top_up(self.member, 2000)
        billing.bill_members(TODAY + timedelta(days=2))
        self.assertEqual(Charge.objects.get().status, "paid")

    def test_direct_debit_is_the_backup(self):
        self.member.mandate_id = "MD-BACKUP"
        self.member.save()
        billing.bill_members(TODAY)
        charge = Charge.objects.get()
        self.assertEqual(charge.status, "processing")
        (payment,) = self.gc.payments.values()
        self.assertEqual((payment["mandate"], payment["amount"]), ("MD-BACKUP", 2500))
        self.assertIn("Direct Debit instead", mail.outbox[0].subject)

    def test_the_amount_is_taken_when_billed(self):
        self.member.monthly_subscription_pence = 3000
        self.member.save()
        top_up(self.member, 3000)
        billing.bill_members(TODAY)
        self.assertEqual(Charge.objects.get().amount_pence, 3000)


class BillDirectDebitTests(BillingTestCase):
    def test_one_payment_for_subscription_and_rent(self):
        member = payer()
        rental = self.rent_locker(member)
        billing.create_charges(TODAY)
        self.assertEqual(billing.bill_members(TODAY), {"direct debit": 1})
        ((payment_id, payment),) = self.gc.payments.items()
        self.assertEqual(payment["amount"], 3300)
        self.assertEqual(payment["description"], "Build Brighton subscription and locker rent")
        rows = Payment.objects.filter(source_id=payment_id)
        self.assertEqual(sorted(r.reason for r in rows), ["locker-rent", "subscription"])
        self.assertTrue(all(r.status == "pending" for r in rows))
        self.assertEqual(set(Charge.objects.values_list("status", flat=True)), {"processing"})
        self.assertEqual(Charge.objects.get(rental=rental).amount_pence, 800)
        member.refresh_from_db()
        self.assertEqual(member.subscription_expires, date(2027, 1, 10))  # charge date + 1 month
        billing.bill_members(TODAY)
        self.assertEqual(len(self.gc.payments), 1)  # never billed twice

    def test_a_crash_after_gocardless_took_the_payment_is_safe_to_rerun(self):
        member = payer()
        billing.create_charges(TODAY)
        charge = Charge.objects.get()
        charge.status, charge.amount_pence = "due", 2500
        charge.save()
        key = f"bbms-charges-{charge.pk}"
        self.gc.create_payment(member.mandate_id, 2500, "x", idempotency_key=key, metadata={})
        billing.bill_members(TODAY)
        self.assertEqual(len(self.gc.payments), 1)
        self.assertEqual(charge.payments.get().source_id, next(iter(self.gc.payments)))

    def test_gocardless_errors_leave_the_charge_due(self):
        payer()
        billing.create_charges(TODAY)
        self.gc.fail_next = "GoCardless is down"
        self.assertEqual(billing.bill_members(TODAY), {"error": 1})
        self.assertEqual(Charge.objects.get().status, "due")
        self.assertFalse(Payment.objects.exists())

    def test_a_mandate_gocardless_says_is_dead_starts_leaving(self):
        """GoCardless refuses a payment because the mandate is failed, cancelled, expired or blocked: treated as its
        "mandate cancelled" notification, rather than asking again every night (shadow report of 2026-12-26)."""
        member = payer(subscription_expires=date(2027, 1, 8))
        self.gc.cancelled_mandates.append(member.mandate_id)
        billing.create_charges(TODAY)
        self.assertEqual(billing.bill_members(TODAY), {"mandate no longer usable": 1})
        member.refresh_from_db()
        self.assertEqual((member.status, member.mandate_id, member.payment_method), ("leaving", "", ""))
        self.assertEqual(Charge.objects.get().status, "cancelled")
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(self.gc.payments, {})
        (email,) = mail.outbox
        self.assertIn("your Direct Debit has ended", email.subject)
        self.assertIn("can't take your monthly payments", email.body)
        self.assertEqual(billing.bill_members(TODAY + timedelta(days=1)), {})

    def test_a_credit_payers_dead_backup_mandate_is_forgotten(self):
        member = payer(Member.PaymentMethod.CREDIT, mandate_id="MD-BACKUP")
        self.gc.cancelled_mandates.append("MD-BACKUP")
        top_up(member, 1000)
        billing.create_charges(TODAY)
        self.assertEqual(billing.bill_members(TODAY), {"mandate no longer usable": 1})
        member.refresh_from_db()
        self.assertEqual((member.status, member.mandate_id, member.payment_method), ("active", "", "balance"))
        self.assertEqual(Charge.objects.get().status, "due")
        self.assertEqual(mail.outbox, [])  # no "trying Direct Debit instead"
        self.assertEqual(billing.bill_members(TODAY + timedelta(days=1)), {"credit too low": 1})
        self.assertIn("couldn't be paid", mail.outbox[0].subject)

    def test_standing_order_and_cash_payers_charges_are_paid_from_credit(self):
        # Their money goes into credit (decided 2026-12-22): a charge is paid from it, or waits for their payment.
        waiting = payer(Member.PaymentMethod.STANDING_ORDER)
        cash = payer(Member.PaymentMethod.CASH)
        top_up(cash, 2500)
        billing.create_charges(TODAY)
        self.assertEqual(billing.bill_members(TODAY), {"waiting for their payment": 1, "paid from credit": 1})
        self.assertEqual(Charge.objects.get(member=waiting).status, "due")
        self.assertEqual(Charge.objects.get(member=cash).status, "paid")
        self.assertEqual(mail.outbox, [])  # told only if a payment that arrives isn't enough


class OnItsWayTests(BillingTestCase):
    """A Direct Debit on its way extends paid-until a month past its charge date (03 §3.3), but not past an earlier
    month that's still unpaid."""

    def charge(self, who, month, status):
        return Charge.objects.create(member=who, charge_date=date(2026, month, 10), status=status, amount_pence=2500)

    def test_a_month_on_from_the_charge_date(self):
        who = payer(subscription_expires=date(2026, 11, 10))
        self.charge(who, 10, Charge.Status.PAID)
        membership.charge_processing(self.charge(who, 11, Charge.Status.DUE))
        who.refresh_from_db()
        self.assertEqual(who.subscription_expires, date(2026, 12, 10))

    def test_not_past_an_earlier_charge_that_failed(self):
        who = payer(subscription_expires=date(2026, 11, 10))
        self.charge(who, 10, Charge.Status.PAID)
        self.charge(who, 11, Charge.Status.FAILED)
        membership.charge_processing(self.charge(who, 12, Charge.Status.DUE))
        who.refresh_from_db()
        self.assertEqual(who.subscription_expires, date(2026, 11, 10))

    def test_an_earlier_charge_on_its_way_covers_its_own_month_only(self):
        who = payer(subscription_expires=date(2026, 11, 10))
        self.charge(who, 10, Charge.Status.PAID)
        self.charge(who, 11, Charge.Status.PROCESSING)
        membership.charge_processing(self.charge(who, 12, Charge.Status.DUE))
        who.refresh_from_db()
        self.assertEqual(who.subscription_expires, date(2026, 12, 10))

    def test_an_old_failed_charge_since_paid_for_doesnt_count(self):
        who = payer(subscription_expires=date(2026, 11, 10))
        self.charge(who, 9, Charge.Status.FAILED)  # years of legacy history can hold one
        self.charge(who, 10, Charge.Status.PAID)
        membership.charge_processing(self.charge(who, 11, Charge.Status.DUE))
        who.refresh_from_db()
        self.assertEqual(who.subscription_expires, date(2026, 12, 10))


class ActivateTests(BillingTestCase):
    def test_direct_debit_payer_is_billed_straight_away(self):
        new = payer(status=Member.Status.SETTING_UP)
        membership.activate(new, TODAY)
        new.refresh_from_db()
        self.assertEqual(new.status, "active")
        self.assertEqual(Charge.objects.get().status, "processing")
        self.assertEqual(len(self.gc.payments), 1)
        self.assertEqual(mail.outbox[0].subject, "Welcome to Build Brighton")

    def test_credit_payer_is_billed_at_night(self):
        new = payer(Member.PaymentMethod.CREDIT, status=Member.Status.SETTING_UP)
        membership.activate(new, TODAY)
        self.assertEqual(Charge.objects.get().status, "due")

    def test_after_the_28th_with_payment_day_1_the_charge_is_next_month(self):
        new = payer(Member.PaymentMethod.CREDIT, day=1, status=Member.Status.SETTING_UP)
        membership.activate(new, date(2026, 12, 30))
        self.assertEqual(Charge.objects.get().charge_date, date(2027, 1, 1))

    def test_nothing_new_while_paid_up(self):
        back = payer(status=Member.Status.LEAVING, subscription_expires=TODAY + timedelta(days=5))
        membership.activate(back, TODAY)
        back.refresh_from_db()
        self.assertEqual(back.status, "active")
        self.assertFalse(Charge.objects.exists())
        self.assertEqual(mail.outbox, [])  # welcome only when first joining


class CheckMembershipsTests(BillingTestCase):
    def setUp(self):
        super().setUp()
        self.now = timezone.make_aware(timezone.datetime(2026, 12, 10, 6, 0))

    def check(self, today=TODAY):
        return membership.check_memberships(today, self.now + (today - TODAY))

    def test_active_member_is_suspended_after_the_grace_period(self):
        late = payer(subscription_expires=TODAY - timedelta(days=11))
        within = payer(subscription_expires=TODAY - timedelta(days=10))
        # Standing orders: 45 days (decided 2026-12-23).
        standing_order = payer(Member.PaymentMethod.STANDING_ORDER, subscription_expires=TODAY - timedelta(days=45))
        standing_order_late = payer(
            Member.PaymentMethod.STANDING_ORDER, subscription_expires=TODAY - timedelta(days=46)
        )
        honorary = payer(status=Member.Status.HONORARY)
        self.assertEqual(self.check()["suspended"], 2)
        for who, status in (
            (late, "suspended"),
            (within, "active"),
            (standing_order, "active"),
            (standing_order_late, "suspended"),
            (honorary, "honorary"),
        ):
            who.refresh_from_db()
            self.assertEqual(who.status, status, who)
        self.assertIn("suspended", mail.outbox[0].subject)

    def test_a_paid_charge_extends_rather_than_suspends(self):
        member = payer(subscription_expires=TODAY - timedelta(days=40))
        Charge.objects.create(member=member, charge_date=TODAY - timedelta(days=5), status="paid", paid_on=TODAY)
        self.assertEqual(self.check()["extended"], 1)
        member.refresh_from_db()
        self.assertEqual((member.status, member.subscription_expires), ("active", date(2027, 1, 5)))

    def test_suspended_member_is_reactivated_by_a_payment_or_leaves_after_30_days(self):
        paid = payer(status=Member.Status.SUSPENDED, suspended_at=self.now - timedelta(days=3))
        Charge.objects.create(member=paid, charge_date=TODAY, status="paid", paid_on=TODAY)
        unpaid = payer(status=Member.Status.SUSPENDED, suspended_at=self.now - timedelta(days=29))
        self.check()
        paid.refresh_from_db()
        unpaid.refresh_from_db()
        self.assertEqual((paid.status, paid.subscription_expires), ("active", date(2027, 1, 10)))
        self.assertEqual(unpaid.status, "suspended")
        self.check(TODAY + timedelta(days=1))
        unpaid.refresh_from_db()
        self.assertEqual((unpaid.status, unpaid.payment_day), ("left", None))

    def test_a_late_payment_while_suspended_reinstates_them_with_their_locker(self):
        late = payer()
        rental = self.rent_locker(late)  # rented while active, then suspended for not paying
        Member.objects.filter(pk=late.pk).update(
            status=Member.Status.SUSPENDED, suspended_at=self.now - timedelta(days=20)
        )
        late.refresh_from_db()
        failed = Charge.objects.create(member=late, charge_date=TODAY - timedelta(days=20), status="failed")
        membership.charge_paid(failed, TODAY)  # paid by card, say, or a retried Direct Debit confirmed
        late.refresh_from_db()
        rental.refresh_from_db()
        self.assertEqual(
            (late.status, late.suspended_at, late.subscription_expires), ("active", None, date(2027, 1, 10))
        )
        self.assertIsNone(rental.ended_at)
        self.check(TODAY + timedelta(days=15))  # past the 30 days the suspension would have lasted
        late.refresh_from_db()
        self.assertEqual(late.status, "active")

    def test_suspended_without_a_date_starts_the_30_days_now(self):
        imported = payer(status=Member.Status.SUSPENDED)
        self.check()
        imported.refresh_from_db()
        self.assertEqual((imported.status, imported.suspended_at), ("suspended", self.now))

    def test_leaving_member_leaves_after_their_paid_time(self):
        staying = payer(status=Member.Status.LEAVING, subscription_expires=TODAY)
        going = payer(status=Member.Status.LEAVING, subscription_expires=TODAY - timedelta(days=1))
        self.check()
        staying.refresh_from_db()
        going.refresh_from_db()
        self.assertEqual((staying.status, going.status), ("leaving", "left"))

    def test_leaving_releases_lockers_cancels_charges_and_tells_the_storage_team(self):
        team = Group.objects.create(name="storage")
        keeper = payer(subscription_expires=TODAY + timedelta(days=20))
        keeper.groups.add(team)
        going = payer(status=Member.Status.LEAVING, subscription_expires=TODAY - timedelta(days=1))
        rental = self.rent_locker(going)
        Charge.objects.create(member=going, charge_date=TODAY + timedelta(days=2))
        self.check()
        rental.refresh_from_db()
        self.assertIsNotNone(rental.ended_at)
        self.assertEqual(Charge.objects.get(member=going).status, "cancelled")
        subjects = sorted(m.subject for m in mail.outbox)
        self.assertEqual(subjects, ["Build Brighton: lockers to clear", "Build Brighton: your membership has ended"])
        to_team = next(m for m in mail.outbox if "clear" in m.subject)
        self.assertEqual(to_team.to, [keeper.email])

    def test_settings_change_the_rules(self):
        SiteSettings.objects.update_or_create(pk=1, defaults={"grace_direct_debit_days": 20})
        member = payer(subscription_expires=TODAY - timedelta(days=15))
        self.check()
        member.refresh_from_db()
        self.assertEqual(member.status, "active")


class CommandTests(BillingTestCase):
    def test_dry_run_changes_nothing_and_sends_nothing(self):
        payer()
        payer(Member.PaymentMethod.CREDIT, subscription_expires=TODAY - timedelta(days=30))
        out = StringIO()
        call_command("create_charges", "--date", TODAY.isoformat(), "--dry-run", stdout=out)
        self.assertIn("Dry run", out.getvalue())
        self.assertIn("subscription 2", out.getvalue())
        self.assertFalse(Charge.objects.exists())
        call_command("create_charges", "--date", TODAY.isoformat(), stdout=StringIO())
        out = StringIO()
        call_command("bill_members", "--date", TODAY.isoformat(), "--dry-run", stdout=out)
        self.assertIn("Would have sent GoCardless 1 request(s)", out.getvalue())
        self.assertEqual(self.gc.payments, {})
        self.assertFalse(Charge.objects.exclude(status="pending").exists())
        call_command("check_memberships", "--date", TODAY.isoformat(), "--dry-run", stdout=StringIO())
        self.assertEqual(mail.outbox, [])
        self.assertFalse(Member.objects.filter(status="suspended").exists())

    def test_running_the_night_twice_makes_nothing_extra(self):
        payer()
        credit = payer(Member.PaymentMethod.CREDIT)
        top_up(credit, 10_000)
        for _ in range(2):
            for job in ("create_charges", "bill_members", "check_memberships"):
                call_command(job, "--date", TODAY.isoformat(), stdout=StringIO())
        self.assertEqual(Charge.objects.count(), 2)
        self.assertEqual(len(self.gc.payments), 1)
        self.assertEqual(Payment.objects.filter(reason="subscription").count(), 2)


HEARTBEATS = {
    "create_charges": "https://hc-ping.example/create",
    "bill_members": "https://hc-ping.example/bill/",
    "check_memberships": "https://hc-ping.example/check",
    "retry_direct_debits": "",
}


@override_settings(JOB_HEARTBEATS=HEARTBEATS)
class HeartbeatTests(BillingTestCase):
    """Each nightly billing job pings its monitor, so a missed or failed night alerts someone (spec 01 §1.8)."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("apps.billing.heartbeat.urllib.request.urlopen")
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)
        today = mock.patch("apps.billing.jobs.timezone", localdate=lambda: TODAY)  # scheduled runs use today
        today.start()
        self.addCleanup(today.stop)

    def pings(self):
        return [(call.args[0].full_url, call.args[0].data.decode()) for call in self.urlopen.call_args_list]

    def test_a_scheduled_run_pings_start_then_success_with_the_counts(self):
        payer()
        call_command("create_charges", stdout=StringIO())
        (start, _), (done, message) = self.pings()
        self.assertEqual(start, "https://hc-ping.example/create/start")
        self.assertEqual(done, "https://hc-ping.example/create")
        self.assertIn("subscription 1", message)
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 10)

    def test_every_billing_job_pings_its_own_url(self):
        for job in ("bill_members", "check_memberships"):
            call_command(job, stdout=StringIO())
        self.assertEqual(
            [url for url, _ in self.pings()],
            [
                "https://hc-ping.example/bill/start",
                "https://hc-ping.example/bill",
                "https://hc-ping.example/check/start",
                "https://hc-ping.example/check",
            ],
        )

    def test_a_crash_pings_fail_and_still_fails_the_job(self):
        with mock.patch(
            "apps.billing.management.commands.bill_members.bill_members", side_effect=RuntimeError("member 7 broke")
        ):
            with self.assertRaises(RuntimeError):
                call_command("bill_members", stdout=StringIO())
        (_, _), (url, message) = self.pings()
        self.assertEqual(url, "https://hc-ping.example/bill/fail")
        self.assertEqual(message, "RuntimeError; see the job's log")  # the error's text could name a member

    def test_runs_by_hand_with_date_or_dry_run_dont_ping(self):
        call_command("create_charges", "--dry-run", stdout=StringIO())
        call_command("create_charges", "--date", TODAY.isoformat(), stdout=StringIO())
        self.urlopen.assert_not_called()

    def test_a_job_without_a_url_sends_nothing(self):
        call_command("retry_direct_debits", stdout=StringIO())
        self.urlopen.assert_not_called()

    def test_a_monitoring_outage_never_stops_billing(self):
        self.urlopen.side_effect = OSError("no route")
        top_up(credit := payer(Member.PaymentMethod.CREDIT), 10_000)
        billing.create_charges(TODAY)
        with self.assertLogs("apps.billing.heartbeat", "WARNING") as logs:
            call_command("bill_members", stdout=StringIO())
        self.assertTrue(credit.charges.filter(status="paid").exists())
        self.assertIn("Heartbeat for bill_members (start) not sent: OSError", logs.output[0])

    def test_the_deploy_check_names_jobs_without_a_heartbeat(self):
        from apps.billing.checks import job_heartbeats_are_configured

        (warning,) = job_heartbeats_are_configured(None)
        self.assertEqual(warning.id, "billing.W004")
        self.assertIn("HEARTBEAT_RETRY_DIRECT_DEBITS", warning.msg)
        with override_settings(JOB_HEARTBEATS={job: "https://x" for job in HEARTBEATS}):
            self.assertEqual(job_heartbeats_are_configured(None), [])


class GoCardlessClientErrorTests(BillingTestCase):
    """The real client tells a dead mandate apart from other refusals (GoCardless's error reason)."""

    def refusal(self, error_class, reason):
        import gocardless_pro.errors

        from apps.billing import gocardless

        client = object.__new__(gocardless.GoCardlessClient)
        body = {"message": "refused", "errors": [{"reason": reason, "message": "refused"}]}

        def refuse():
            raise getattr(gocardless_pro.errors, error_class)(body)

        with self.assertRaises(gocardless.GoCardlessError) as caught, self.assertLogs("apps.billing", "WARNING"):
            client._call("take a Direct Debit payment", refuse)
        return caught.exception

    def test_an_inactive_mandate(self):
        self.assertTrue(self.refusal("InvalidStateError", "mandate_is_inactive").mandate_gone)

    def test_other_refusals(self):
        self.assertFalse(self.refusal("InvalidStateError", "payment_already_submitted").mandate_gone)
        self.assertFalse(self.refusal("ValidationFailedError", "mandate_is_inactive").mandate_gone)

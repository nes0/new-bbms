"""The payment providers' webhooks on the shadow site: handled as dry runs, with a note for the comparison (08 §8.3)."""

from datetime import timedelta
from urllib.parse import urlencode

from django.test import override_settings
from django.utils import timezone

from apps.billing.models import GoCardlessEvent
from apps.billing.tests.test_webhooks import WebhookTestCase, event
from apps.members.models import Member
from apps.payments.models import Payment, PayPalNotification
from apps.payments.paypal import FAKE_ACCOUNT
from apps.payments.tests.test_paypal import PayPalTestCase

from . import compare
from .models import MirroredRequest, ShadowJobRun


@override_settings(SHADOW_SITE=True)
class GoCardlessOnTheShadowTests(WebhookTestCase):
    def test_a_webhook_is_handled_and_noted_and_kept_until_the_morning_copy(self):
        who, charge, payment_id = self.billed(legacy_id=4321)
        Payment.objects.create(
            member=who, reason="subscription", source="gocardless", status="paid", amount_pence=2000,
            source_id="PM-OLD-STYLE",
        )  # fmt: skip
        expires = Member.objects.get(pk=who.pk).subscription_expires
        response = self.send(
            event("payments", "confirmed", {"payment": payment_id}),
            event("payments", "confirmed", {"payment": "PM-OLD-STYLE"}),  # an old-style subscription's payment
            event("payments", "confirmed", {"payment": "PM-UNKNOWN"}),
        )
        self.assertEqual(response.status_code, 204)
        charge.refresh_from_db()
        who.refresh_from_db()
        # kept, so a tap or a job later in the night sees it, as it would live
        self.assertEqual((charge.status, charge.payments.get().status), ("paid", "paid"))
        self.assertEqual(who.subscription_expires.isoformat(), "2027-01-12")
        self.assertEqual(GoCardlessEvent.objects.count(), 3)

        run = ShadowJobRun.objects.get(job="gocardless_webhook")
        self.assertEqual(
            run.effects["members"],
            [{"member": 4321, "field": "subscription_expires", "old": expires.isoformat(), "new": "2027-01-12"}],
        )
        known, old_style, unknown = run.effects["events"]
        self.assertEqual((known["member"], known["handled"], known["outcome"]), (4321, True, "paid (1 charge(s))"))
        self.assertEqual(
            (old_style["member"], old_style["handled"], old_style["outcome"]),
            (4321, False, "an old-style subscription's payment: not recorded"),
        )
        self.assertEqual((unknown["handled"], unknown["outcome"]), (False, "not a payment BBMS knows"))
        self.assertEqual(MirroredRequest.objects.get().path, "/gocardless/webhook")

        section = compare.webhook_events([run])
        self.assertEqual((section["matched"], section["differences"], section["explained"]), (1, 1, 1))
        self.assertEqual([row["resource"] for row in section["rows"]], ["PM-UNKNOWN", "PM-OLD-STYLE"])
        self.assertEqual(section["rows"][1]["explained"], compare.OLD_STYLE)
        self.assertIn("GoCardless 1", section["notes"][0])

    def test_a_bad_signature_is_still_refused(self):
        self.assertEqual(self.send(event("payments", "created", {"payment": "PM1"}), secret="wrong").status_code, 403)
        self.assertFalse(ShadowJobRun.objects.exists())

    @override_settings(SHADOW_SITE=False)
    def test_other_sites_keep_what_the_webhook_did(self):
        _, charge, payment_id = self.billed()
        self.send(event("payments", "confirmed", {"payment": payment_id}))
        charge.refresh_from_db()
        self.assertEqual(charge.status, "paid")
        self.assertFalse(ShadowJobRun.objects.exists())


@override_settings(SHADOW_SITE=True, PAYPAL_OLD_ACCOUNT_EMAILS=[FAKE_ACCOUNT])
class PayPalOnTheShadowTests(PayPalTestCase):
    def test_a_notification_is_handled_and_noted_and_kept_until_the_morning_copy(self):
        who = self.paypal_payer(legacy_id=4322)
        self.assertEqual(self.pays(who).status_code, 200)
        self.assertEqual(Payment.objects.get(member=who).amount_pence, 2500)
        self.assertEqual(PayPalNotification.objects.count(), 1)
        run = ShadowJobRun.objects.get(job="paypal_ipn")
        self.assertEqual(
            [(p["member"], p["reason"], p["source"], p["amount_pence"]) for p in run.effects["payments"]],
            [(4322, "balance", "paypal", 2500)],  # to their credit: no charge is due yet
        )
        (noted,) = run.effects["events"]
        self.assertEqual(
            (noted["event"], noted["member"], noted["handled"]), ("paypal subscr_payment Completed", 4322, True)
        )
        self.assertEqual(MirroredRequest.objects.get().path, "/paypal-ipn")

    def test_the_ipn_address_is_open_on_the_shadow(self):
        data = urlencode({"receiver_email": FAKE_ACCOUNT, "txn_type": "subscr_signup", "subscr_id": "I-NEW"})
        response = self.client.post("/paypal-ipn", data, content_type="application/x-www-form-urlencoded")
        self.assertEqual(response.status_code, 200)  # not sent to log in


class ReportTests(WebhookTestCase):
    def test_no_copies_yet(self):
        section = compare.webhook_events([])
        self.assertEqual((section["matched"], section["differences"]), (0, 0))
        self.assertIn("Copies received: none", section["notes"][0])

    def test_billing_runs_are_counted_apart_from_webhooks(self):
        now = timezone.now()
        runs = [
            ShadowJobRun.objects.create(job=job, run_for=now.date(), ran_at=now - timedelta(hours=1), effects={})
            for job in ("bill_members", "gocardless_webhook", "paypal_ipn")
        ]
        section = compare.payments(runs, now - timedelta(days=1), now)
        self.assertIn("1 dry-run billing job run(s)", section["notes"][0])

    def test_payments_legacys_billing_created_overnight_match_the_shadows_own_direct_debits(self):
        now = timezone.now()
        for legacy_id, source_id in ((4400, "PM-LEGACY-BILLED"), (4401, "PM-OLD-STYLE")):
            who = Member.objects.create_user(f"m{legacy_id}@example.com", None, legacy_id=legacy_id)
            Payment.objects.create(
                member=who, reason="subscription", source="gocardless-variable", status="pending", amount_pence=2000,
                source_id=source_id,
            )  # fmt: skip
        unknown = {"handled": False, "member": None, "outcome": "not a payment BBMS knows"}
        runs = [
            ShadowJobRun.objects.create(
                job="bill_members", run_for=now.date(), ran_at=now, effects={
                    "payments": [{"member": 4400, "reason": "subscription", "source": "gocardless-variable",
                                  "amount_pence": 2000}]
                },
            ),
            ShadowJobRun.objects.create(
                job="gocardless_webhook", run_for=now.date(), ran_at=now, effects={
                    "events": [
                        {"event": "payments created", "resource": "PM-LEGACY-BILLED", **unknown},
                        {"event": "payments created", "resource": "PM-OLD-STYLE", **unknown},
                    ]
                },
            ),
        ]  # fmt: skip
        section = compare.webhook_events(runs)
        self.assertEqual((section["matched"], section["differences"]), (1, 1))
        self.assertEqual((section["rows"][0]["resource"], section["rows"][0]["member"]), ("PM-OLD-STYLE", 4401))
        self.assertIn("1 payment(s) created by legacy's billing", " ".join(section["notes"]))

    def test_a_payment_a_member_made_on_legacys_pages_during_the_day_is_explained(self):
        now = timezone.now()
        who = Member.objects.create_user("m4402@example.com", None, legacy_id=4402)
        Payment.objects.create(
            member=who, reason="balance", source="gocardless-variable", status="pending", amount_pence=2500,
            source_id="PM-TOP-UP", created_at=now - timedelta(hours=3),
        )  # fmt: skip
        unknown = {"handled": False, "member": None, "outcome": "not a payment BBMS knows"}
        runs = [
            ShadowJobRun.objects.create(
                job="gocardless_webhook", run_for=now.date(), ran_at=now - timedelta(hours=3),
                effects={"events": [{"event": "payments created", "resource": "PM-TOP-UP", **unknown}]},
            )
        ]  # fmt: skip
        section = compare.webhook_events(runs, now - timedelta(days=1), now)
        self.assertEqual((section["differences"], section["explained"]), (0, 1))
        self.assertEqual(section["rows"][0]["explained"], "made in legacy during the day (credit top-up)")
        self.assertEqual(section["rows"][0]["member"], 4402)

"""Emailing the daily comparison report: the one email the shadow site sends (spec 08 §8.3)."""

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from . import report_email
from .models import ComparisonReport

CONFIGURED = dict(
    SHADOW_SITE=True,
    SHADOW_REPORT_TO=["build-team@example.com"],
    SHADOW_REPORT_FROM="BBMS shadow <shadow@example.com>",
    SHADOW_REPORT_EMAIL_HOST="smtp.example.com",
    SHADOW_REPORT_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SITE_URL="https://shadow.example.com",
)


def report(differences=2):
    rows = [{"member": 7, "shadow": "allowed", "legacy": "refused"}, {"member": 8, "shadow": "x", "legacy": "y"}]
    return ComparisonReport.objects.create(
        made_at=timezone.now(),
        covers_to=timezone.now(),
        differences=differences,
        sections=[
            {"title": "Door and machine decisions", "matched": 40, "differences": 2, "rows": rows, "notes": ["n"]},
            {"title": "Credit", "matched": 874, "differences": 0, "rows": [], "notes": []},
        ],
    )


class ReportEmailTests(TestCase):
    @override_settings(**CONFIGURED)
    def test_the_report_is_emailed_to_the_build_team_only(self):
        made = report()
        self.assertTrue(report_email.send(made))
        message = mail.outbox[0]
        self.assertEqual(message.to, ["build-team@example.com"])
        self.assertEqual(message.from_email, "BBMS shadow <shadow@example.com>")
        self.assertIn("BBMS shadow: 2 differences", message.subject)
        self.assertIn("Door and machine decisions: 40 matched, 2 differ", message.body)
        self.assertIn("member: 7 · shadow: allowed · legacy: refused", message.body)
        self.assertIn(f"https://shadow.example.com/shadow/reports/{made.pk}/", message.body)

    @override_settings(**{**CONFIGURED, "SHADOW_REPORT_TO": []})
    def test_not_sent_until_configured(self):
        self.assertFalse(report_email.send(report()))
        self.assertEqual(mail.outbox, [])

    @override_settings(**{**CONFIGURED, "SHADOW_SITE": False})
    def test_never_from_any_other_site(self):
        self.assertFalse(report_email.send(report()))

    @override_settings(**{**CONFIGURED, "SHADOW_REPORT_EMAIL_BACKEND": "apps.shadow.test_report_email.Broken"})
    def test_a_mail_server_that_fails_is_logged_not_raised(self):
        with self.assertLogs("apps.shadow.report_email", "WARNING"):
            self.assertFalse(report_email.send(report()))


class Broken:
    def __init__(self, *args, **kwargs):
        pass

    def send_messages(self, messages):
        raise ConnectionRefusedError("no mail server")

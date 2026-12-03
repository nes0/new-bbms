"""The shadow site (spec 08 §8.3): real data, but it reaches nobody, and only admins can see it."""

import io
import json
import os
import subprocess
import sys

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from apps.billing import emails
from apps.members.models import Member

# Every service the shadow site must not reach, set as the live site would set it.
LIVE_LOOKING = {
    "EMAIL_HOST": "smtp.example.com",
    "EMAIL_HOST_PASSWORD": "x",
    "GOCARDLESS_ACCESS_TOKEN": "live_x",
    "STRIPE_SECRET_KEY": "sk_live_x",
    "PAYPAL_ACCOUNT_EMAIL": "treasurer@example.com",
    "DISCORD_BOT_TOKEN": "x",
    "DISCORD_CLIENT_ID": "1",
    "DISCORD_CLIENT_SECRET": "x",
    "DISCORD_GUILD_ID": "1",
    "MOODLE_TOKEN": "x",
    "OIDC_RSA_PRIVATE_KEY": "-----BEGIN PRIVATE KEY-----",
    "HEARTBEAT_BILL_MEMBERS": "https://hc-ping.com/x",
    "ID_DOCUMENT_KEYS": "aQWajohxse7vEZwzCxE6dD7-5rH69c0vj9oYwNe_LjQ=",
}
SHOW = (
    "import json, django; from django.conf import settings as s; print(json.dumps({"
    "'email': s.EMAIL_BACKEND, 'host': s.EMAIL_HOST, 'gc': s.GOCARDLESS_ACCESS_TOKEN, 'stripe': s.STRIPE_SECRET_KEY,"
    "'paypal': s.PAYPAL_ACCOUNT_EMAIL, 'discord': s.DISCORD_BOT_TOKEN, 'moodle': s.MOODLE_TOKEN,"
    "'oidc': s.OAUTH2_PROVIDER['OIDC_ENABLED'] or bool(s.OIDC_RSA_PRIVATE_KEY),"
    "'heartbeats': any(s.JOB_HEARTBEATS.values()), 'id_keys': s.ID_DOCUMENT_KEYS}))"
)


def load_settings(**env):
    """Load the settings in a fresh Python, as a deployed site would, with these environment variables."""
    environment = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "bbms.settings",
        "DEBUG": "False",
        "SECRET_KEY": "test-only-" + "x" * 50,
        "ALLOWED_HOSTS": "shadow.example.com",
        **env,
    }
    return subprocess.run(
        [sys.executable, "-c", SHOW], env=environment, cwd=settings.BASE_DIR, capture_output=True, text=True
    )


class ShadowSettingsTests(SimpleTestCase):
    def test_every_outside_service_is_switched_off_whatever_the_environment_says(self):
        result = load_settings(SHADOW_SITE="True", **LIVE_LOOKING)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {
                "email": "django.core.mail.backends.dummy.EmailBackend",
                "host": "",
                "gc": "",
                "stripe": "",
                "paypal": "",
                "discord": "",
                "moodle": "",
                "oidc": False,
                "heartbeats": False,
                "id_keys": [],
            },
        )

    def test_the_same_environment_without_shadow_site_keeps_them(self):
        shown = json.loads(load_settings(**LIVE_LOOKING).stdout)
        self.assertEqual(shown["stripe"], "sk_live_x")
        self.assertTrue(shown["heartbeats"])

    def test_never_with_the_demo_fakes_or_debug(self):
        for other in ({"DEMO_SITE": "True"}, {"DEBUG": "True"}):
            result = load_settings(SHADOW_SITE="True", **other)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SHADOW_SITE can't be used with DEBUG or DEMO_SITE", result.stderr)


@override_settings(SHADOW_SITE=True)
class ShadowSiteTests(TestCase):
    def setUp(self):
        self.member = Member.objects.create_user(
            "kim@example.com", "a-good-password", given_name="Kim", family_name="K"
        )
        self.admin = Member.objects.create_user(
            "ada@example.com", "a-good-password", given_name="Ada", family_name="L", is_staff=True
        )

    def test_visitors_are_sent_to_log_in(self):
        response = self.client.get("/account/")
        self.assertRedirects(response, "/accounts/login/?next=/account/", fetch_redirect_response=False)
        self.assertContains(self.client.get("/accounts/login/"), "Shadow site")

    def test_members_who_arent_admins_are_refused(self):
        self.client.force_login(self.member)
        response = self.client.get("/account/")
        self.assertEqual(response.status_code, 403)
        self.assertIn(b"Only admins can use it", response.content)

    def test_admins_can_use_it_with_the_banner(self):
        self.client.force_login(self.admin)
        response = self.client.get("/account/")
        self.assertContains(response, "Shadow site.")

    def test_mirrored_device_requests_and_the_health_check_get_through(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        # Not sent to log in (the device API answers for itself: here, an unknown device).
        response = self.client.get("/acs/test")
        self.assertNotEqual(response.status_code, 302)
        response = self.client.post("/api/devices/v2/access", content_type="application/json", data={})
        self.assertNotEqual(response.status_code, 302)

    def test_password_resets_and_joining_are_closed(self):
        self.assertEqual(self.client.get("/accounts/password_reset/").status_code, 302)

    def test_emails_are_never_sent(self):
        self.assertTrue(emails.is_suppressed())

    def test_billing_jobs_always_run_as_a_dry_run(self):
        out = io.StringIO()
        call_command("create_charges", stdout=out)
        self.assertIn("Shadow site: running as a dry run.", out.getvalue())
        self.assertIn("Dry run (nothing changed)", out.getvalue())


class NotTheShadowSiteTests(TestCase):
    def test_other_sites_are_unaffected(self):
        self.assertFalse(settings.SHADOW_SITE)
        self.assertFalse(emails.is_suppressed())
        self.assertNotContains(self.client.get("/accounts/login/"), "Shadow site")

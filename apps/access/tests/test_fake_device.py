"""The fake device page and its demo data are for local development only."""

from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from apps.access.models import Device, KeyFob
from apps.equipment.models import Equipment, Induction
from apps.members.models import Member


class FakeDevicePageTests(TestCase):
    def test_hidden_on_the_live_site(self):
        self.assertEqual(self.client.get("/dev/fake-device/").status_code, 404)

    @override_settings(DEBUG=True)
    def test_shown_when_debugging(self):
        response = self.client.get("/dev/fake-device/")
        self.assertContains(response, "Fake machine reader")
        self.assertContains(response, "access/fake_device.js")

    @override_settings(SHADOW_SITE=True)
    def test_shown_on_the_shadow_site_without_logging_in(self):
        self.assertContains(self.client.get("/dev/fake-device/"), "This is the shadow site")
        self.assertEqual(self.client.get("/dev/fake-exit/").status_code, 302)  # the other fakes stay admins-only


class CreateDemoDeviceTests(TestCase):
    def run_command(self):
        out = StringIO()
        call_command("create_demo_device", stdout=out)
        return out.getvalue()

    def test_refuses_without_debug(self):
        with self.assertRaises(CommandError):
            self.run_command()

    @override_settings(DEBUG=True)
    def test_creates_a_working_demo_and_can_run_again(self):
        self.run_command()
        output = self.run_command()
        key = output.split("Reader API key (shown once): ")[1].split()[0]
        self.assertEqual(Device.for_api_key(key).device_id, "demo-laser")
        self.assertEqual(Equipment.objects.filter(slug="demo-laser").count(), 1)
        self.assertEqual(KeyFob.objects.filter(member__email__startswith="demo-").count(), 4)
        self.assertIn("0001000001", output)
        trained = Member.objects.get(email="demo-trained@example.com")
        self.assertTrue(Induction.objects.get(member=trained, category="demo-laser").is_trained)
        self.assertFalse(Induction.objects.filter(member__email="demo-untrained@example.com").exists())

    @override_settings(SHADOW_SITE=True)
    def test_on_the_shadow_site_real_fobs_need_no_training(self):
        output = self.run_command()
        self.assertIn("No training needed", output)
        self.assertFalse(Equipment.objects.get(slug="demo-laser").requires_induction)
        self.assertFalse(Member.objects.filter(email__startswith="demo-").exists())
        key = output.split("Reader API key (shown once): ")[1].split()[0]
        self.assertEqual(Device.for_api_key(key).device_id, "demo-laser")
        someone = Member.objects.create_user("someone@example.com", None)
        someone.status = Member.Status.ACTIVE
        someone.save()
        KeyFob.objects.create(member=someone, tag_id="700012d68733", active=True)
        response = self.client.post(
            "/api/devices/v2/access",
            {"card": "700012d68733"},
            content_type="application/json",
            headers={"Authorization": f"Bearer {key}"},
        )
        self.assertTrue(response.json()["allowed"], response.json())

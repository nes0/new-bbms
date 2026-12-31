"""Sounder tuning: an admin chooses a reader's sounder note and volume by ear while commissioning it (05 §5.4)."""

import json
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.access.models import Device
from apps.access.tests.test_api_v2 import V2TestCase
from apps.equipment import sounder
from apps.equipment.models import Equipment, SounderTuning
from apps.equipment.tests.helpers import laser
from apps.members.models import Member


class SounderApiTests(V2TestCase):
    def setUp(self):
        super().setUp()
        self.machine = laser()
        self.reader = self.make_device("laser", Device.Role.EQUIPMENT)

    def check_in(self):
        return self.call(self.reader, "check-in", {"event": "heartbeat", "cache_version": None}).json()

    def ask(self, body=None):
        return self.call(self.reader, "sounder", body or {"frequency_hz": None, "volume": None, "played": None})

    def test_the_machine_object_carries_the_saved_settings(self):
        self.assertEqual(self.check_in()["machine"]["sounder"], {"frequency_hz": 2880, "volume": 100, "tuning": False})

    def test_starting_says_tuning_and_has_the_reader_play_the_saved_settings_once(self):
        self.machine.sounder_frequency_hz, self.machine.sounder_volume = 3100, 80
        self.machine.save()
        sounder.start(self.machine)
        self.assertTrue(self.check_in()["machine"]["sounder"]["tuning"])
        body = self.ask().json()
        self.assertEqual(
            body, {"tuning": True, "frequency_hz": 3100, "volume": 80, "pattern": "fob", "play_id": body["play_id"]}
        )
        self.assertGreaterEqual(body["play_id"], 1)

    def test_the_machine_object_keeps_the_saved_settings_while_others_are_tried(self):
        sounder.start(self.machine)
        sounder.try_settings(self.machine, frequency_hz=3500, volume=40)
        self.assertEqual(self.check_in()["machine"]["sounder"], {"frequency_hz": 2880, "volume": 100, "tuning": True})

    def test_each_new_frequency_or_volume_or_play_is_a_new_play_id(self):
        sounder.start(self.machine)
        first = self.ask().json()["play_id"]
        sounder.try_settings(self.machine, frequency_hz=3150)
        second = self.ask().json()
        self.assertEqual((second["frequency_hz"], second["play_id"]), (3150, first + 1))
        sounder.try_settings(self.machine, frequency_hz=3150)  # no change, no new play
        self.assertEqual(self.ask().json()["play_id"], first + 1)
        sounder.try_settings(self.machine, pattern="all")  # the pattern alone doesn't play
        self.assertEqual(self.ask().json()["play_id"], first + 1)
        sounder.try_settings(self.machine, play=True)
        body = self.ask().json()
        self.assertEqual((body["pattern"], body["play_id"]), ("all", first + 2))

    def test_what_the_reader_played_and_when_it_asked_are_kept_for_the_page(self):
        sounder.start(self.machine)
        self.ask({"frequency_hz": 3100, "volume": 80, "played": 6})
        reader = sounder.snapshot(self.machine)["reader"]
        self.assertEqual((reader["played"], reader["frequency_hz"], reader["volume"]), (6, 3100, 80))
        self.assertIsNotNone(reader["called_at"])

    def test_not_tuning_is_tuning_false(self):
        self.assertEqual(self.ask().json(), {"tuning": False})
        sounder.start(self.machine)
        sounder.cancel(self.machine)
        self.assertEqual(self.ask().json(), {"tuning": False})

    def test_tuning_ends_by_itself_after_a_while_with_no_change(self):
        sounder.start(self.machine, now=timezone.now() - sounder.TUNE_FOR - timedelta(seconds=1))
        self.assertEqual(self.ask().json(), {"tuning": False})
        self.assertFalse(self.check_in()["machine"]["sounder"]["tuning"])
        self.assertFalse(sounder.try_settings(self.machine, frequency_hz=3000))

    def test_a_change_from_the_admin_keeps_it_going(self):
        start = timezone.now() - sounder.TUNE_FOR + timedelta(minutes=1)
        sounder.start(self.machine, now=start)
        sounder.try_settings(self.machine, volume=50)
        self.assertGreater(SounderTuning.objects.get().until, timezone.now() + timedelta(minutes=14))

    def test_save_keeps_the_settings_tried_ends_tuning_and_bumps_the_config_version(self):
        version = self.machine.config_version
        sounder.start(self.machine)
        sounder.try_settings(self.machine, frequency_hz=3420, volume=60)
        self.assertTrue(sounder.save(self.machine))
        self.machine.refresh_from_db()
        self.assertEqual((self.machine.sounder_frequency_hz, self.machine.sounder_volume), (3420, 60))
        self.assertGreater(self.machine.config_version, version)
        self.assertEqual(self.check_in()["machine"]["sounder"], {"frequency_hz": 3420, "volume": 60, "tuning": False})

    def test_save_after_tuning_ended_by_itself_changes_nothing(self):
        sounder.start(self.machine, now=timezone.now() - sounder.TUNE_FOR - timedelta(seconds=1))
        self.assertFalse(sounder.save(self.machine))
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.sounder_frequency_hz, 2880)

    def test_cancel_leaves_the_saved_settings_and_starting_doesnt_bump_the_config_version(self):
        version = self.machine.config_version
        sounder.start(self.machine)
        sounder.try_settings(self.machine, frequency_hz=3420)
        sounder.cancel(self.machine)
        self.machine.refresh_from_db()
        self.assertEqual((self.machine.sounder_frequency_hz, self.machine.config_version), (2880, version))

    def test_play_ids_go_on_rising_across_tunings(self):
        sounder.start(self.machine)
        first = self.ask().json()["play_id"]
        sounder.cancel(self.machine)
        sounder.start(self.machine)
        self.assertGreater(self.ask().json()["play_id"], first)

    def test_malformed_requests_are_a_400(self):
        sounder.start(self.machine)
        for body in ({"played": "6"}, {"volume": 101}, {"frequency_hz": True}, {"played": -1}):
            response = self.ask(body)
            self.assertEqual(response.status_code, 400, body)
            self.assertEqual(response.json()["error"], "bad_field")

    def test_a_door_reader_gets_409(self):
        door = self.make_device("front-door", Device.Role.ENTRY)
        self.assertEqual(self.call(door, "sounder", {}).status_code, 409)


class SounderAdminTests(TestCase):
    def setUp(self):
        self.admin = Member.objects.create_superuser("boss@example.com", "a-good-password")
        self.client.force_login(self.admin)
        self.machine = laser()
        Device.objects.create(name="laser", device_id="laser", role=Device.Role.EQUIPMENT)
        self.url = reverse("admin:equipment_equipment_sounder", args=[self.machine.pk])
        self.state_url = reverse("admin:equipment_equipment_sounder_state", args=[self.machine.pk])

    def change(self, **body):
        return self.client.post(self.state_url, json.dumps(body), content_type="application/json")

    def test_the_machine_page_links_to_it(self):
        page = self.client.get(reverse("admin:equipment_equipment_change", args=[self.machine.pk]))
        self.assertContains(page, self.url)

    def test_start_try_and_save(self):
        self.client.post(self.url, {"action": "start"})
        self.assertContains(self.client.get(self.url), "Stop at this note")
        data = self.change(frequency_hz=3300, volume=70, pattern="on").json()
        self.assertEqual(data["trying"]["frequency_hz"], 3300)
        self.assertEqual((data["trying"]["volume"], data["trying"]["pattern"]), (70, "on"))
        response = self.client.post(self.url, {"action": "save"}, follow=True)
        self.assertContains(response, "Sounder saved: 3300 Hz, 70%.")
        self.machine.refresh_from_db()
        self.assertEqual((self.machine.sounder_frequency_hz, self.machine.sounder_volume), (3300, 70))
        self.assertFalse(sounder.is_tuning(self.machine))

    def test_cancel(self):
        self.client.post(self.url, {"action": "start"})
        self.change(frequency_hz=3300)
        self.client.post(self.url, {"action": "cancel"})
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.sounder_frequency_hz, 2880)
        self.assertFalse(sounder.is_tuning(self.machine))

    def test_values_out_of_range_are_refused(self):
        self.client.post(self.url, {"action": "start"})
        for body in ({"frequency_hz": 999}, {"frequency_hz": 6001}, {"volume": 101}, {"pattern": "tune"}):
            self.assertEqual(self.change(**body).status_code, 400, body)
        self.assertEqual(SounderTuning.objects.get().frequency_hz, 2880)

    def test_a_change_after_tuning_ended_says_so(self):
        response = self.change(frequency_hz=3000)
        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.json()["tuning"])

    def test_the_saved_settings_can_also_be_typed_on_the_machine_page_within_range(self):
        form = Equipment._meta.get_field("sounder_frequency_hz")
        self.assertEqual([v.limit_value for v in form.validators], [1000, 6000])

    def test_staff_without_change_permission_cant_use_it(self):
        clerk = Member.objects.create_user("clerk@example.com", "a-good-password", is_staff=True)
        self.client.force_login(clerk)
        self.assertEqual(self.client.post(self.url, {"action": "start"}).status_code, 403)
        self.assertEqual(self.change(frequency_hz=3000).status_code, 403)
        self.assertFalse(sounder.is_tuning(self.machine))

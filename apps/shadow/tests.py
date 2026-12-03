"""The shadow site's record of the devices' requests and its answers (spec 08 §8.3, layer 4)."""

import json

from django.test import TestCase, override_settings

from apps.access.models import Device, KeyFob
from apps.members.models import Member

from .models import MirroredRequest

TAG = "700012D68733"  # made up


@override_settings(SHADOW_SITE=True)
class RecordingTests(TestCase):
    def setUp(self):
        self.door = Device(name="Front door", device_id="main-door", role=Device.Role.ENTRY)
        self.key = self.door.generate_api_key()
        self.door.save()

    def post(self, path, data, **headers):
        return self.client.post(path, data=json.dumps(data), content_type="application/json", **headers)

    def test_a_mirrored_tap_and_the_shadows_answer_are_recorded(self):
        response = self.post(
            "/acs/activity",
            {"tagId": TAG, "device": "main-door", "occurredAt": "1796327291"},
            HTTP_APIKEY=self.key,
            HTTP_X_BBMS_MIRROR="live",
        )
        record = MirroredRequest.objects.get()
        self.assertEqual(
            (record.method, record.path, record.device_id, record.tag, record.status, record.mirrored),
            ("POST", "/acs/activity", "main-door", TAG, response.status_code, True),
        )
        self.assertIn('"tagId"', record.request_body)
        self.assertEqual(record.response_body, response.content.decode())

    def test_the_device_api_still_reads_the_request(self):
        member = Member.objects.create_user("kim@example.com", "a-good-password", given_name="Kim", family_name="K")
        KeyFob.objects.create(member=member, tag_id=TAG)
        response = self.post("/acs/activity", {"tagId": TAG, "device": "main-door"}, HTTP_APIKEY=self.key)
        # The view saw the body: it found Kim's fob (not a member with door access, so not let in; not "unknown").
        record = MirroredRequest.objects.get()
        self.assertNotIn("unknown", record.response_body.lower())
        self.assertEqual(record.status, response.status_code)
        self.assertFalse(record.mirrored)

    def test_a_status_lookup_records_the_tag_from_the_address(self):
        self.client.get(f"/acs/status/{TAG}", HTTP_APIKEY=self.key)
        self.assertEqual(MirroredRequest.objects.get().tag, TAG)

    def test_a_refused_key_is_recorded_with_the_device_it_claimed(self):
        self.post("/acs/activity", {"tagId": TAG, "device": "main-door"}, HTTP_APIKEY="wrong")
        record = MirroredRequest.objects.get()
        self.assertEqual((record.status, record.device_id), (403, "main-door"))

    def test_other_pages_arent_recorded(self):
        self.client.get("/healthz")
        self.client.get("/accounts/login/")
        self.assertFalse(MirroredRequest.objects.exists())


class NotTheShadowSiteTests(TestCase):
    def test_nothing_is_recorded_on_other_sites(self):
        self.client.post("/acs/activity", data="{}", content_type="application/json", HTTP_APIKEY="x")
        self.assertFalse(MirroredRequest.objects.exists())

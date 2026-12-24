"""Notifications on members' phones and browsers (apps/notifications/push.py)."""

import base64
import json
import os
from io import StringIO
from unittest import mock

import http_ece
import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from django.core.management import call_command
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.members.models import Member
from apps.notifications import push
from apps.notifications.models import PushSubscription
from apps.notifications.notify import notify

KEY = push.new_private_key()
FCM = "https://fcm.googleapis.com/fcm/send/made-up-device-1"
APPLE = "https://web.push.apple.com/QmFkZ2UtbWFkZS11cA"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def browser_keys():
    """What a browser makes when it subscribes: its key pair and a 16-byte secret."""
    private = ec.generate_private_key(ec.SECP256R1())
    point = private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    secret = os.urandom(16)
    return private, b64(point), b64(secret), secret


def member(email):
    return Member.objects.create_user(email, "a-good-password", given_name=email.split("@")[0].title())


def device(owner, endpoint=FCM):
    _private, p256dh, auth, _secret = browser_keys()
    return PushSubscription.objects.create(member=owner, endpoint=endpoint, p256dh=p256dh, auth=auth)


def response(status):
    reply = requests.Response()
    reply.status_code = status
    return reply


@override_settings(WEB_PUSH_PRIVATE_KEY=KEY, WEB_PUSH_CONTACT="mailto:noreply@example.com")
class SendingTests(TestCase):
    def setUp(self):
        self.kim = member("kim@example.com")

    def test_only_the_browser_can_read_the_message(self):
        private, p256dh, auth, secret = browser_keys()
        subscription = PushSubscription(member=self.kim, endpoint=FCM, p256dh=p256dh, auth=auth)
        body = push.encrypt(subscription, b'{"body": "Hello"}')
        self.assertNotIn(b"Hello", body)
        plain = http_ece.decrypt(body, private_key=private, auth_secret=secret, version="aes128gcm")
        self.assertEqual(plain, b'{"body": "Hello"}')

    def test_each_request_is_signed_for_the_push_service(self):
        headers = push._headers(FCM)
        self.assertEqual(headers["Content-Encoding"], "aes128gcm")
        scheme, rest = headers["Authorization"].split(" ", 1)
        self.assertEqual(scheme, "vapid")
        fields = dict(part.split("=", 1) for part in rest.split(","))
        self.assertEqual(fields["k"], push.public_key())
        header, claims, signature = fields["t"].split(".")
        payload = json.loads(unb64(claims))
        self.assertEqual(payload["aud"], "https://fcm.googleapis.com")
        self.assertEqual(payload["sub"], "mailto:noreply@example.com")
        raw = unb64(signature)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(push.public_key()))
        public.verify(der, f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # raises if it's wrong

    def test_a_sent_notification_is_recorded(self):
        subscription = device(self.kim)
        with mock.patch("apps.notifications.push.requests.post", return_value=response(201)) as post:
            self.assertTrue(push.send(subscription, {"body": "Hi"}))
        self.assertEqual(post.call_args.args[0], FCM)
        subscription.refresh_from_db()
        self.assertIsNotNone(subscription.last_sent_at)

    def test_a_device_that_has_gone_is_forgotten(self):
        subscription = device(self.kim)
        with mock.patch("apps.notifications.push.requests.post", return_value=response(410)):
            self.assertFalse(push.send(subscription, {"body": "Hi"}))
        self.assertFalse(PushSubscription.objects.exists())

    def test_a_push_service_that_is_down_keeps_the_device(self):
        subscription = device(self.kim)
        with mock.patch("apps.notifications.push.requests.post", side_effect=requests.ConnectionError("down")):
            self.assertFalse(push.send(subscription, {"body": "Hi"}))
        with mock.patch("apps.notifications.push.requests.post", return_value=response(500)):
            self.assertFalse(push.send(subscription, {"body": "Hi"}))
        self.assertTrue(PushSubscription.objects.exists())


@override_settings(WEB_PUSH_PRIVATE_KEY=KEY)
class NotifyPushesTests(TestCase):
    def setUp(self):
        self.kim = member("kim@example.com")
        device(self.kim)
        device(self.kim, APPLE)

    def test_a_notification_goes_to_each_of_the_members_devices_once_saved(self):
        with mock.patch("apps.notifications.push.send", return_value=True) as send:
            with self.captureOnCommitCallbacks(execute=True):
                notification = notify(self.kim, "Your new address has been approved.", url="/account/")
                send.assert_not_called()  # not until it's saved
        self.assertEqual(send.call_count, 2)
        payload = send.call_args.args[1]
        self.assertEqual(payload["body"], "Your new address has been approved.")
        self.assertEqual(payload["url"], f"/notifications/{notification.pk}/")  # opening it marks it read

    def test_a_notification_with_no_link_opens_the_list(self):
        with mock.patch("apps.notifications.push.send", return_value=True) as send:
            with self.captureOnCommitCallbacks(execute=True):
                notify(self.kim, "Hello")
        self.assertEqual(send.call_args.args[1]["url"], "/notifications/")

    def test_a_repeat_is_not_pushed_again(self):
        with mock.patch("apps.notifications.push.send", return_value=True) as send:
            with self.captureOnCommitCallbacks(execute=True):
                notify(self.kim, "First", key="trusted_status")
                notify(self.kim, "Again", key="trusted_status")
        self.assertEqual(send.call_count, 2)  # two devices, once each

    def test_nothing_is_pushed_for_a_change_that_is_rolled_back(self):
        with mock.patch("apps.notifications.push.send", return_value=True) as send:
            with self.captureOnCommitCallbacks(execute=True):
                try:
                    with transaction.atomic():
                        notify(self.kim, "Never happened")
                        raise RuntimeError
                except RuntimeError:
                    pass
        send.assert_not_called()

    def test_a_push_problem_never_breaks_what_told_the_member(self):
        with mock.patch("apps.notifications.push.send", side_effect=ValueError("broken")):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertIsNotNone(notify(self.kim, "Still in the list"))

    @override_settings(WEB_PUSH_PRIVATE_KEY="")
    def test_nothing_is_pushed_without_a_key(self):
        with mock.patch("apps.notifications.push.send") as send:
            with self.captureOnCommitCallbacks(execute=True):
                notify(self.kim, "Site only")
        send.assert_not_called()


@override_settings(WEB_PUSH_PRIVATE_KEY=KEY)
class TurningItOnTests(TestCase):
    def setUp(self):
        self.kim = member("kim@example.com")
        self.client.force_login(self.kim)

    def subscribe(self, endpoint=FCM, **keys):
        _private, p256dh, auth, _secret = browser_keys()
        body = {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth, **keys}}
        return self.client.post(
            reverse("notifications:push-on"),
            json.dumps(body),
            content_type="application/json",
            HTTP_USER_AGENT="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile Safari/604.1",
        )

    def test_a_member_turns_it_on_for_a_device(self):
        self.assertEqual(self.subscribe().status_code, 200)
        subscription = PushSubscription.objects.get()
        self.assertEqual((subscription.member, subscription.endpoint), (self.kim, FCM))
        self.assertEqual(subscription.device, "iPhone · Safari")

    def test_only_the_browsers_own_push_services_are_accepted(self):
        for endpoint in (
            "http://fcm.googleapis.com/fcm/send/x",
            "https://fcm.googleapis.com.example.com/x",
            "https://example.com/fcm.googleapis.com/x",
            "https://notpush.apple.com/x",
            "https://169.254.169.254/latest/meta-data",
        ):
            self.assertEqual(self.subscribe(endpoint).status_code, 400, endpoint)
        self.assertFalse(PushSubscription.objects.exists())

    def test_bad_keys_are_refused(self):
        self.assertEqual(self.subscribe(p256dh="bm90LWEta2V5").status_code, 400)
        self.assertEqual(self.subscribe(auth="c2hvcnQ").status_code, 400)

    def test_a_device_someone_else_had_becomes_this_members(self):
        sam = member("sam@example.com")
        device(sam)
        self.subscribe()
        self.assertEqual(PushSubscription.objects.get().member, self.kim)

    @override_settings(WEB_PUSH_PRIVATE_KEY="")
    def test_not_without_a_key(self):
        self.assertEqual(self.subscribe().status_code, 503)

    def test_turning_it_off_only_touches_the_members_own_device(self):
        sam = member("sam@example.com")
        device(sam, APPLE)
        self.subscribe()
        for endpoint in (FCM, APPLE):
            self.client.post(reverse("notifications:push-off"), json.dumps({"endpoint": endpoint}), "application/json")
        self.assertEqual(list(PushSubscription.objects.values_list("endpoint", flat=True)), [APPLE])

    def test_signing_out_stops_notifications_on_that_device_only(self):
        device(self.kim, APPLE)  # another of their devices
        self.subscribe()
        self.client.post(reverse("logout"))
        self.assertEqual(list(PushSubscription.objects.values_list("endpoint", flat=True)), [APPLE])

    def test_off_on_every_device(self):
        device(self.kim)
        device(self.kim, APPLE)
        self.client.post(reverse("notifications:push-off-everywhere"))
        self.assertFalse(PushSubscription.objects.exists())

    def test_a_test_notification(self):
        device(self.kim)
        with mock.patch("apps.notifications.push.send", return_value=True) as send:
            reply = self.client.post(reverse("notifications:push-test"))
        self.assertEqual(reply.json(), {"reached": 1})
        self.assertIn("working", send.call_args.args[1]["body"])

    def test_the_page_offers_it(self):
        device(self.kim)
        page = self.client.get(reverse("notifications:list"))
        self.assertContains(page, "On your phone")
        self.assertContains(page, f'data-key="{push.public_key()}"')
        self.assertContains(page, "Turned on for 1 device")

    @override_settings(WEB_PUSH_PRIVATE_KEY="")
    def test_the_page_doesnt_offer_it_without_a_key(self):
        self.assertNotContains(self.client.get(reverse("notifications:list")), "On your phone")

    def test_the_service_worker_shows_them(self):
        script = self.client.get("/sw.js").content.decode()
        self.assertIn('addEventListener("push"', script)
        self.assertIn('addEventListener("notificationclick"', script)


class KeyTests(TestCase):
    def test_push_keys_makes_a_usable_key(self):
        out = StringIO()
        call_command("push_keys", stdout=out)
        key = out.getvalue().strip()
        self.assertEqual(len(unb64(key)), 32)
        with override_settings(WEB_PUSH_PRIVATE_KEY=key):
            self.assertEqual(len(unb64(push.public_key())), 65)

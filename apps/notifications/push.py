"""
Phone and browser notifications (Web Push; spec 06 §6.5).

A member turns notifications on for a device on their notifications page; the browser gives BBMS an address at its
push service (Google's for Chrome and Android, Apple's for Safari and iPhones, Mozilla's for Firefox) and two keys.
From then on, everything `notify` adds to the member's list is also sent to each of their devices, encrypted so only
that browser can read it (RFC 8291), and signed so the push service knows it's from BBMS (VAPID, RFC 8292).

What's sent is what the list shows: the message and a link to open it. Sending happens after the database change is
saved, and a device that's gone (the member turned notifications off in their phone's settings, or uninstalled the
app) is forgotten the first time the push service says so. On an iPhone, notifications only work once BBMS has been
added to the Home Screen.

BBMS only ever sends to the push services' own addresses (`PUSH_SERVICES`), never to one a browser made up.
"""

import base64
import json
import logging
import os
import time
from urllib.parse import urlsplit

import http_ece
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from py_vapid import Vapid02

from .models import PushSubscription

logger = logging.getLogger(__name__)

# The push services of the browsers members use. A subscription anywhere else is refused.
PUSH_SERVICES = (
    "fcm.googleapis.com",  # Chrome, Edge (new), Android, Samsung Internet, Opera
    "web.push.apple.com",  # Safari on Mac, iPhone and iPad
    ".push.apple.com",
    "updates.push.services.mozilla.com",  # Firefox
    ".notify.windows.com",  # Edge on Windows
)
TIMEOUT = 5  # seconds: a slow push service mustn't hold up a page or a job for long
TIME_TO_LIVE = 24 * 60 * 60  # if the phone is off, the push service keeps the notification this long


class PushError(Exception):
    """The browser's subscription can't be used."""


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def enabled() -> bool:
    return bool(settings.WEB_PUSH_PRIVATE_KEY)


def _vapid() -> Vapid02:
    return Vapid02.from_raw(settings.WEB_PUSH_PRIVATE_KEY.encode())


def public_key() -> str:
    """For the browser (its `applicationServerKey`): the public half of WEB_PUSH_PRIVATE_KEY."""
    point = _vapid().public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return _b64encode(point)


def new_private_key() -> str:
    """A new WEB_PUSH_PRIVATE_KEY (`manage.py push_keys`)."""
    number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    return _b64encode(number.to_bytes(32, "big"))


def check_endpoint(endpoint: str) -> str:
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not any(host == s or (s.startswith(".") and host.endswith(s)) for s in PUSH_SERVICES):
        raise PushError("That isn't a push service BBMS knows.")
    if len(endpoint) > PushSubscription._meta.get_field("endpoint").max_length:
        raise PushError("That push address is too long.")
    return endpoint


def check_keys(p256dh: str, auth: str) -> tuple[str, str]:
    try:
        point, secret = _b64decode(p256dh), _b64decode(auth)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except (ValueError, TypeError) as error:
        raise PushError("The browser's keys aren't valid.") from error
    if len(secret) != 16:
        raise PushError("The browser's keys aren't valid.")
    return p256dh, auth


def encrypt(subscription: PushSubscription, data: bytes) -> bytes:
    """The message as only that browser can read it (RFC 8291, aes128gcm)."""
    return http_ece.encrypt(
        data,
        salt=os.urandom(16),
        private_key=ec.generate_private_key(ec.SECP256R1()),
        dh=_b64decode(subscription.p256dh),
        auth_secret=_b64decode(subscription.auth),
        version="aes128gcm",
    )


def _headers(endpoint: str) -> dict:
    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 60 * 60}
    claims["sub"] = settings.WEB_PUSH_CONTACT
    return {
        **_vapid().sign(claims),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(TIME_TO_LIVE),
        "Urgency": "normal",
    }


def send(subscription: PushSubscription, payload: dict) -> bool:
    """Send one notification to one device. False if it didn't go; a device that's gone is forgotten."""
    try:
        response = requests.post(
            subscription.endpoint,
            data=encrypt(subscription, json.dumps(payload).encode()),
            headers=_headers(subscription.endpoint),
            timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        logger.warning("Push to member %s's device failed: %s", subscription.member_id, error)
        return False
    if response.status_code in (404, 410):
        logger.info("Member %s's device has gone (push service said %s)", subscription.member_id, response.status_code)
        subscription.delete()
        return False
    if response.status_code >= 300:
        logger.warning(
            "Push to member %s's device refused: %s %s",
            subscription.member_id,
            response.status_code,
            response.text[:200],
        )
        return False
    PushSubscription.objects.filter(pk=subscription.pk).update(last_sent_at=timezone.now())
    return True


def payload_for(notification) -> dict:
    from apps.site_settings.models import SiteSettings

    return {
        "title": SiteSettings.load().space_name,
        "body": notification.message,
        "url": f"/notifications/{notification.pk}/" if notification.url else "/notifications/",
        "tag": f"notification-{notification.pk}",
    }


def send_to_member(member_id: int, payload: dict) -> int:
    """Send to each of the member's devices. Returns how many it reached."""
    if not enabled():
        return 0
    return sum(send(subscription, payload) for subscription in PushSubscription.objects.filter(member_id=member_id))


def push_soon(notification) -> None:
    """Send a new notification to the member's devices once it's saved (never for one that's rolled back)."""
    if not enabled() or not PushSubscription.objects.filter(member_id=notification.member_id).exists():
        return
    member_id, payload = notification.member_id, payload_for(notification)

    def go():
        try:
            send_to_member(member_id, payload)
        except Exception:  # noqa: BLE001 - a push problem must never break what told the member
            logger.exception("Push for notification %s failed", payload["tag"])

    transaction.on_commit(go)

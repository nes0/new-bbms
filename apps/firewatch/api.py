"""
Device API v2 for the fire watch (spec 05 §5.11). Authentication, errors and the shared helpers are the access app's
(apps/access/api_v2.py), which also hands fob taps on the fire-watch node here.

- `POST hot-work` (fire-watch node): hot work started or ended (a current clamp or flame sensor), or the button.
- `GET fire-watch` (fire-watch node, entry and exit readers): the watch as BBMS sees it now.
"""

import hashlib
import json

from django.http import HttpResponseNotModified, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.access.api_v2 import ApiError, device_api_v2, event_time, json_body
from apps.access.models import Device
from apps.site_settings.models import SiteSettings

from . import rules
from .models import HotWorkEvent, HotWorkSource


def fire_watch_node_or_error(device):
    if device.role != Device.Role.FIRE_WATCH:
        raise ApiError(409, "wrong_device_role", "Only the fire-watch node reports hot work.")


def node_config(device) -> dict:
    """What the node needs to measure hot work, sent with every check-in."""
    return {
        "watch_minutes": SiteSettings.load().fire_watch_minutes,
        "sources": [
            {
                "source": s.source,
                "name": s.name,
                "current_threshold_amps": str(s.current_threshold_amps)
                if s.current_threshold_amps is not None
                else None,
            }
            for s in HotWorkSource.objects.filter(device=device)
        ],
    }


def hot_work_fields(data):
    """(event, source, occurred_at) from a request or an offline event; ApiError for bad ones."""
    event = data.get("event")
    if event not in HotWorkEvent.Event.values:
        raise ApiError(400, "bad_event", 'event must be "started", "ended" or "button".')
    source = data.get("source", "")
    if event != HotWorkEvent.Event.BUTTON and (not isinstance(source, str) or not 0 < len(source) <= 30):
        raise ApiError(400, "bad_field", "source is needed: the clamp or sensor, as named in BBMS.")
    at = None
    if data.get("at") is not None:
        at = event_time(data, "at")
        if at is None:
            raise ApiError(400, "bad_field", "at must be a unix time.")
    return event, source, at


@require_http_methods(["POST"])
@device_api_v2
def hot_work(request):
    device = request.device
    fire_watch_node_or_error(device)
    event, source, at = hot_work_fields(json_body(request))
    if not device.enabled:
        raise ApiError(409, "device_disabled")
    watch, recorded = rules.report_hot_work(device, event, source, at)
    return JsonResponse({"recorded": recorded, "fire_watch": rules.payload(watch)})


@require_http_methods(["GET"])
@device_api_v2
def fire_watch(request):
    if request.device.role == Device.Role.EQUIPMENT:
        raise ApiError(409, "wrong_device_role", "For the fire-watch node and the readers by the door.")
    body = {"fire_watch": rules.current_payload()}
    etag = '"' + hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:8] + '"'
    if request.headers.get("If-None-Match") == etag:
        response = HttpResponseNotModified()
    else:
        response = JsonResponse(body)
    response["ETag"] = etag
    return response


def node_access(device, fob, reason) -> dict:
    """A fob tapped on the fire-watch node. Anyone with a fob may do the check (decided 2026-12-20)."""
    if not device.enabled:
        return {"allowed": False, "reason": "device_disabled", "display_name": None, "fire_watch": None}
    if fob is None:
        return {"allowed": False, "reason": reason, "display_name": None, "fire_watch": rules.current_payload()}
    now = timezone.now()
    result, watch = rules.tap_on_node(fob.member, now)
    return {
        "allowed": result in (rules.RECORDED, rules.NOTED),
        "reason": result,
        "display_name": fob.member.display_name,
        "fire_watch": rules.payload(watch, now),
    }


def record_offline_event(device, event, fob) -> str:
    """The node's offline queue (09 §9.7): `fire_check` (a tap it accepted) and `hot_work` reports."""
    if event.get("type") == "hot_work":
        try:
            kind, source, _ = hot_work_fields(event)
        except ApiError:
            return "invalid"
        at = event_time(event, "occurred_at")
        if at is None:
            return "invalid"
        rules.report_hot_work(device, kind, source, at)
        return "recorded"
    occurred_at = event_time(event, "occurred_at")
    if occurred_at is None:
        return "invalid"
    if fob is None:
        return "unknown_fob"
    return rules.record_offline_check(fob.member, occurred_at)

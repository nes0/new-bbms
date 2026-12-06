"""On the shadow site, record every device request and payment provider webhook, and the shadow's answer (spec 08
§8.3, layer 4)."""

import json
import logging
import re
import time

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

DEVICE_PATHS = ("/acs/", "/api/devices/")
WEBHOOK_PATHS = ("/gocardless/webhook", "/paypal-ipn")
MAX_BODY = 4000  # characters kept of each request and answer
STATUS_PATH = re.compile(r"^/acs/status/([^/?]+)")


def _text(raw: bytes) -> str:
    return raw[:MAX_BODY].decode("utf-8", errors="replace")


def _tag(path: str, body: bytes) -> str:
    match = STATUS_PATH.match(path)
    if match:
        return match.group(1)[:50]
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        return ""
    if isinstance(data, dict):
        return str(data.get("tagId") or data.get("tag") or data.get("card") or "")[:50]
    return ""


def record_device_requests(get_response):
    """Does nothing except on the shadow site, and only for the device API's and the webhooks' paths."""

    def middleware(request):
        if not (settings.SHADOW_SITE and request.path.startswith(DEVICE_PATHS + WEBHOOK_PATHS)):
            return get_response(request)
        body = request.body  # read now (Django keeps it), so the view can still read it
        started = time.monotonic()
        response = get_response(request)
        try:
            from .models import MirroredRequest

            device = getattr(request, "device", None)
            device_id = getattr(device, "device_id", "")
            if not device_id:
                try:
                    data = json.loads(body or b"{}")
                    device_id = str(data.get("device", "")) if isinstance(data, dict) else ""
                except ValueError:
                    device_id = ""
            MirroredRequest.objects.create(
                received_at=timezone.now(),
                mirrored="HTTP_X_BBMS_MIRROR" in request.META,
                method=request.method[:10],
                path=request.get_full_path()[:500],
                device_id=device_id[:100],
                tag=_tag(request.path, body),
                request_body=_text(body),
                status=response.status_code,
                response_body=_text(getattr(response, "content", b"")),
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception:  # noqa: BLE001 - a record that can't be kept must never change the answer
            logger.exception("Couldn't record a device request on the shadow site")
        return response

    return middleware

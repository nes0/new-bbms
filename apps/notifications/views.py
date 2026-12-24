"""The member's notifications page (spec 06 §6.5). Members only ever see and change their own."""

import json

from django.contrib.auth.decorators import login_required
from django.contrib.auth.signals import user_logged_out
from django.core.paginator import Paginator
from django.dispatch import receiver
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import push
from .models import Notification, PushSubscription

PER_PAGE = 25


def _mine(request):
    return Notification.objects.filter(member=request.user)


def _back(request):
    """Back to the same page of the list after a button."""
    url = reverse("notifications:list")
    page = request.POST.get("page", "")
    return redirect(f"{url}?page={page}" if page.isdigit() else url)


@login_required
def notifications(request):
    only_unread = request.GET.get("show") == "unread"
    items = _mine(request)
    if only_unread:
        items = items.filter(unread=True)
    page = Paginator(items, PER_PAGE).get_page(request.GET.get("page"))
    devices = list(PushSubscription.objects.filter(member=request.user))
    return render(
        request,
        "notifications/list.html",
        {
            "page": page,
            "only_unread": only_unread,
            "push_key": push.public_key() if push.enabled() else "",
            "push_devices": devices,
            "push_endpoints": [device.endpoint for device in devices],
        },
    )


@login_required
def open_notification(request, notification_id):
    """Following a notification's link counts as reading it."""
    notification = get_object_or_404(_mine(request), pk=notification_id)
    if notification.unread:
        notification.unread = False
        notification.save(update_fields=["unread"])
    return redirect(notification.url or reverse("notifications:list"))


@login_required
@require_POST
def mark(request, notification_id, state):
    if state not in ("read", "unread"):
        raise Http404
    notification = get_object_or_404(_mine(request), pk=notification_id)
    notification.unread = state == "unread"
    notification.save(update_fields=["unread"])
    return _back(request)


@login_required
@require_POST
def mark_all_read(request):
    _mine(request).filter(unread=True).update(unread=False)
    return _back(request)


# --- notifications on this phone or browser (push.py) ---

PUSH_ENDPOINT = "push_endpoint"  # in the session: the device turned on while signed in, forgotten at sign-out


def _device(user_agent: str) -> str:
    """A rough name for the device, so a member can tell their devices apart."""
    ua = user_agent.lower()
    system = next(
        (
            name
            for key, name in (
                ("iphone", "iPhone"),
                ("ipad", "iPad"),
                ("android", "Android"),
                ("windows", "Windows"),
                ("mac os", "Mac"),
                ("linux", "Linux"),
            )
            if key in ua
        ),
        "",
    )
    browser = next(
        (
            name
            for key, name in (
                ("edg/", "Edge"),
                ("firefox", "Firefox"),
                ("samsungbrowser", "Samsung Internet"),
                ("chrome", "Chrome"),
                ("safari", "Safari"),
            )
            if key in ua
        ),
        "",
    )
    return " · ".join(part for part in (system, browser) if part)[:200]


def _json_body(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@login_required
@require_POST
def push_subscribe(request):
    """The browser's subscription, from the "Turn on" button (static/js/push.js)."""
    if not push.enabled():
        return JsonResponse({"error": "Notifications to phones aren't set up on this site."}, status=503)
    data = _json_body(request)
    keys = data.get("keys") if isinstance(data.get("keys"), dict) else {}
    try:
        endpoint = push.check_endpoint(str(data.get("endpoint", "")))
        p256dh, auth = push.check_keys(str(keys.get("p256dh", "")), str(keys.get("auth", "")))
    except push.PushError as error:
        return JsonResponse({"error": str(error)}, status=400)
    # A device someone else turned on before is now this member's: one person signed out and another signed in.
    PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={
            "member": request.user,
            "p256dh": p256dh,
            "auth": auth,
            "device": _device(request.headers.get("User-Agent", "")),
        },
    )
    request.session[PUSH_ENDPOINT] = endpoint
    return JsonResponse({"on": True})


@login_required
@require_POST
def push_unsubscribe(request):
    endpoint = str(_json_body(request).get("endpoint", ""))
    PushSubscription.objects.filter(member=request.user, endpoint=endpoint).delete()
    if request.session.get(PUSH_ENDPOINT) == endpoint:
        del request.session[PUSH_ENDPOINT]
    return JsonResponse({"on": False})


@login_required
@require_POST
def push_test(request):
    from apps.site_settings.models import SiteSettings

    payload = {
        "title": SiteSettings.load().space_name,
        "body": "Notifications are working on this device.",
        "url": reverse("notifications:list"),
        "tag": "test",
    }
    reached = push.send_to_member(request.user.pk, payload)
    return JsonResponse({"reached": reached})


@login_required
@require_POST
def push_off_everywhere(request):
    """For a lost phone: stop notifications on every device."""
    PushSubscription.objects.filter(member=request.user).delete()
    request.session.pop(PUSH_ENDPOINT, None)
    return redirect(reverse("notifications:list"))


@receiver(user_logged_out)
def forget_device_at_sign_out(sender, request, user, **kwargs):
    """Signing out of a shared device stops your notifications arriving on it."""
    endpoint = request.session.get(PUSH_ENDPOINT) if request is not None else None
    if user is not None and endpoint:
        PushSubscription.objects.filter(member=user, endpoint=endpoint).delete()

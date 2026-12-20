"""
The fire watch after hot work (spec 05 §5.11).

Our insurers require the space to stay occupied, and someone to look for anything smouldering, for 60 minutes after
any hot work. The fire-watch node in the metal shop reports hot work: a welder's current going up and down, or the
"Hot work" button. Each report of the end of hot work (or a press) restarts the timer. A watch ends when:

1. anyone taps a fob on the fire-watch node once the check is due;
2. anyone logged in presses "Fire check done" on the website once it's due;
3. a member taps out on the exit reader once it's due (assumed: they'd have seen a fire on the way out);
4. nobody does any of those for the "give up after" setting: it ends "not confirmed", and the fire safety role is
   told.

The last person tapping out before the check is due is a breach of the rule: the fire safety role is told at once.
"""

import math
from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.notifications.notify import notify_role
from apps.site_settings.models import SiteSettings

from .models import FireWatch, HotWorkEvent, HotWorkSource

FIRE_SAFETY_ROLE = "fire-safety"
HOT_WORK, WATCHING, CHECK_DUE = "hot_work", "watching", "check_due"
BUTTON = "button"
STUCK_AFTER = timedelta(hours=24)  # hot work "in progress" this long means a lost "ended" report: give up on it

# What a tap on the fire-watch node did (its `reason`).
RECORDED, NOTED, TOO_EARLY, NO_WATCH = "fire_check_recorded", "hot_work_noted", "too_early", "no_watch"


def _minutes(name):
    return timedelta(minutes=getattr(SiteSettings.load(), name))


def open_watch(now=None, *, lock=False):
    """The watch running now, if any (watches past their time are ended first)."""
    now = now or timezone.now()
    expire_overdue(now)
    watches = FireWatch.objects.filter(ended_at__isnull=True)
    if lock:
        watches = watches.select_for_update()
    return watches.order_by("-started_at").first()


def state(watch, now=None):
    now = now or timezone.now()
    if watch is None or watch.ended_at:
        return None
    if watch.active_sources or watch.check_due_at is None:
        return HOT_WORK
    return CHECK_DUE if now >= watch.check_due_at else WATCHING


def source_names(device) -> dict:
    return {s.source: s.name for s in HotWorkSource.objects.filter(device=device)} if device else {}


def payload(watch, now=None) -> dict | None:
    """The watch as a device or page shows it, or None when there's no watch."""
    now = now or timezone.now()
    current = state(watch, now)
    if current is None:
        return None

    def stamp(moment):
        return int(moment.timestamp()) if moment else None

    return {
        "state": current,
        "started_at": stamp(watch.started_at),
        "hot_work_ended_at": stamp(watch.hot_work_ended_at) if current != HOT_WORK else None,
        "check_due_at": stamp(watch.check_due_at) if current != HOT_WORK else None,
        "sources": payload_sources(watch),
        "hot_work_by": watch.hot_work_by.display_name if watch.hot_work_by else None,
        "left_empty": watch.left_empty_at is not None,
    }


def current_payload(now=None) -> dict | None:
    now = now or timezone.now()
    return payload(open_watch(now), now)


# --- hot work reported by the fire-watch node ---


@transaction.atomic
def report_hot_work(device, event, source, at=None, now=None):
    """Record a report from the node. Returns (the watch or None, whether it was new). Resending is harmless."""
    now = now or timezone.now()
    at = min(at or now, now)  # a fast node clock mustn't push the check into the future
    source = BUTTON if event == HotWorkEvent.Event.BUTTON else source
    if HotWorkEvent.objects.filter(device=device, event=event, source=source, occurred_at=at).exists():
        return open_watch(now), False

    watch = open_watch(now, lock=True)
    if watch is None:
        too_old = event != HotWorkEvent.Event.STARTED and at + _minutes("fire_watch_minutes") <= now
        if too_old:
            # A late report (from the node's offline queue) of hot work whose hour is over: keep it, start nothing.
            HotWorkEvent.objects.create(device=device, event=event, source=source, occurred_at=at, received_at=now)
            return None, True
        watch = FireWatch.objects.create(device=device, started_at=at)

    if source not in watch.sources:
        watch.sources = [*watch.sources, source]
    active = [s for s in watch.active_sources if s != source]
    if event == HotWorkEvent.Event.STARTED:
        active.append(source)
    else:  # ended, or the button: the hour starts again from now
        latest = max(at, watch.hot_work_ended_at) if watch.hot_work_ended_at else at
        watch.hot_work_ended_at = latest
        watch.check_due_at = latest + _minutes("fire_watch_minutes")
    watch.active_sources = active
    if watch.device is None:
        watch.device = device
    watch.save()
    HotWorkEvent.objects.create(watch=watch, device=device, event=event, source=source, occurred_at=at, received_at=now)
    return watch, True


# --- ending a watch ---


def _end(watch, how, member, when):
    watch.ended_at, watch.ended_how, watch.ended_by = when, how, member
    watch.save(update_fields=["ended_at", "ended_how", "ended_by"])


@transaction.atomic
def tap_on_node(member, now=None):
    """A fob tapped on the fire-watch node: the check, if it's due; otherwise who's doing the hot work."""
    now = now or timezone.now()
    watch = open_watch(now, lock=True)
    current = state(watch, now)
    if current is None:
        return NO_WATCH, None
    if current == CHECK_DUE:
        _end(watch, FireWatch.Ending.FOB, member, now)
        return RECORDED, watch
    if watch.hot_work_by is None:
        watch.hot_work_by = member
        watch.save(update_fields=["hot_work_by"])
        return NOTED, watch
    return TOO_EARLY, watch


@transaction.atomic
def check_on_website(member, now=None):
    """The "Fire check done" button. Returns (RECORDED, TOO_EARLY or NO_WATCH, the watch)."""
    now = now or timezone.now()
    watch = open_watch(now, lock=True)
    current = state(watch, now)
    if current is None:
        return NO_WATCH, None
    if current != CHECK_DUE:
        return TOO_EARLY, watch
    _end(watch, FireWatch.Ending.WEBSITE, member, now)
    return RECORDED, watch


@transaction.atomic
def after_exit_tap(member, now=None) -> str:
    """Called once a tap out has been recorded. Returns "recorded" (the tap ended a due watch), "left_empty" (a
    breach: they were the last one in before the check was due) or "" (nothing to do with a watch)."""
    from apps.access import activity

    now = now or timezone.now()
    watch = open_watch(now, lock=True)
    current = state(watch, now)
    if current is None:
        return ""
    if current == CHECK_DUE:
        _end(watch, FireWatch.Ending.EXIT, member, now)
        return "recorded"
    if activity.count(now) == 0 and watch.left_empty_at is None:
        watch.left_empty_at, watch.left_empty_by = now, member
        watch.save(update_fields=["left_empty_at", "left_empty_by"])
        _tell_left_empty(watch, member, now)
        return "left_empty"
    return ""


@transaction.atomic
def record_offline_check(member, occurred_at, now=None) -> str:
    """A check the node accepted while BBMS couldn't be reached. It counts if it came once the check was due, even if
    the watch has since been given up on (it was done, BBMS just didn't hear)."""
    now = now or timezone.now()
    when = min(occurred_at, now)
    watch = FireWatch.objects.select_for_update().filter(started_at__lte=when).order_by("-started_at").first()
    if watch is None:
        return NO_WATCH
    if watch.ended_at and watch.ended_how != FireWatch.Ending.TIMED_OUT:
        return "already_checked"
    if watch.check_due_at is None or when < watch.check_due_at or watch.active_sources:
        return TOO_EARLY
    _end(watch, FireWatch.Ending.FOB, member, when)
    return RECORDED


def expire_overdue(now=None) -> int:
    """End the watches nobody checked in time ("not confirmed"), telling the fire safety role. Returns how many."""
    now = now or timezone.now()
    give_up = _minutes("fire_watch_give_up_minutes")
    ended = 0
    for watch in FireWatch.objects.filter(ended_at__isnull=True):
        if watch.active_sources or watch.check_due_at is None:
            last = watch.events.order_by("-occurred_at").values_list("occurred_at", flat=True).first()
            if (last or watch.started_at) > now - STUCK_AFTER:
                continue  # hot work in progress
            when = now
        elif watch.check_due_at + give_up <= now:
            when = watch.check_due_at + give_up
        else:
            continue
        _end(watch, FireWatch.Ending.TIMED_OUT, None, when)
        ended += 1
        if watch.left_empty_at is None:  # a breach was reported already
            _tell_timed_out(watch)
    return ended


# --- telling the fire safety role (06 §6.5) ---


def _at(moment):
    return f"{timezone.localtime(moment):%H:%M}"


def _what(watch):
    names = payload_sources(watch)
    return f" ({', '.join(names)})" if names else ""


def payload_sources(watch):
    names = source_names(watch.device)
    return [names.get(s, "hot work button" if s == BUTTON else s) for s in watch.sources]


def _tell_left_empty(watch, member, now):
    if watch.check_due_at and not watch.active_sources:
        early = math.ceil((watch.check_due_at - now).total_seconds() / 60)
        timing = (
            f"{early} minute{'s' if early != 1 else ''} before the fire check was due. Hot work ended at "
            f"{_at(watch.hot_work_ended_at)}{_what(watch)}."
        )
    else:
        timing = f"while hot work was still in progress{_what(watch)}."
    notify_role(
        FIRE_SAFETY_ROLE,
        admins=True,
        message=f"Fire watch broken: the last person ({member.display_name}) left at {_at(now)}, {timing}",
        kind="fire_watch_left_empty",
        key=f"fire-watch-{watch.pk}-left_empty",
        url=reverse("admin:firewatch_firewatch_change", args=[watch.pk]),
    )


def _tell_timed_out(watch):
    ended = f"after hot work ended at {_at(watch.hot_work_ended_at)}" if watch.hot_work_ended_at else "after hot work"
    notify_role(
        FIRE_SAFETY_ROLE,
        admins=True,
        message=f"Fire watch not confirmed: nobody did the fire check {ended}{_what(watch)}.",
        kind="fire_watch_timed_out",
        key=f"fire-watch-{watch.pk}-timed_out",
        url=reverse("admin:firewatch_firewatch_change", args=[watch.pk]),
    )

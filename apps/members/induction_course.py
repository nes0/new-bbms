"""
The online general induction course and the grace period (spec 05 §5.9, decided 2026-12-03).

Legacy key holders whose general induction legacy never confirmed keep access at cutover: the import assumes it
(`Member.induction_assumed`). Once the general induction course is on Moodle (the setting `general_induction_course`),
they must complete it within a grace period of entries: days on which the door let them in after the course was set
(the setting `induction_course_entries`, plus any extra an admin gave). After that the door refuses them
(`induction_course_needed`) until it's done. Completing it turns the assumed induction into a real one.

New members whose induction is confirmed once the course exists need the course as well (proposed, 05 §5.9). Members
inducted the usual way before then are never affected.

Members are told without emailing people who aren't around: currently active members when the course is set, everyone
else at their next visit (`tell_members`, from the 15-minute Moodle job), and again when 3 entries are left.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.site_settings.models import SiteSettings

logger = logging.getLogger(__name__)

WARN_AT = 3  # entries left when the member is reminded
REASON = "induction_course_needed"


@dataclass
class Grace:
    """A member with an assumed induction, while the course isn't done: entries used and allowed."""

    used: int
    allowed: int
    today_counted: bool  # the door already let them in today (a later tap today is the same entry)

    @property
    def left(self) -> int:
        return max(self.allowed - self.used, 0)

    @property
    def used_up(self) -> bool:
        return self.used >= self.allowed and not self.today_counted


def course_id(config=None):
    return (config or SiteSettings.load()).general_induction_course


def course_done(member, course) -> bool:
    from apps.moodle.completion import has_completed

    return has_completed(member, course)


def entry_days(member, since: date) -> set[date]:
    """The days, from `since`, on which the door let this member in."""
    from apps.access.models import AccessEvent

    start = timezone.make_aware(datetime.combine(since, datetime.min.time()))
    times = AccessEvent.objects.filter(member=member, kind=AccessEvent.Kind.ENTRY, occurred_at__gte=start).values_list(
        "occurred_at", flat=True
    )
    return {timezone.localdate(when) for when in times}


def grace(member, config=None, today=None) -> Grace | None:
    """The member's grace period, or None if it doesn't apply (no course yet, no assumed induction, or done)."""
    config = config or SiteSettings.load()
    course = course_id(config)
    if not (course and member.induction_assumed) or course_done(member, course):
        return None
    days = entry_days(member, config.general_induction_course_since or timezone.localdate())
    allowed = config.induction_course_entries + member.induction_extra_entries
    return Grace(used=len(days), allowed=allowed, today_counted=(today or timezone.localdate()) in days)


def needs_course(member, config=None, today=None) -> bool:
    """Whether the door should refuse this member until they've done the course (05 §5.9). Only called for members
    whose induction is otherwise confirmed."""
    config = config or SiteSettings.load()
    course = course_id(config)
    if not course:
        return False
    if member.induction_assumed:
        period = grace(member, config, today)
        return period is not None and period.used_up
    # A member inducted once the course existed needs it too (proposed 2026-12-03: both the course and in person).
    since = config.general_induction_course_since
    inducted = member.inducted_at and timezone.localdate(member.inducted_at)
    return bool(since and inducted and inducted >= since and not course_done(member, course))


def completed(member, finished_at):
    """The member has finished the general induction course: an assumed induction becomes a real one."""
    from .models import MemberChange

    if not member.induction_assumed:
        return
    member.induction_assumed = False
    member.induction_completed = True
    member.inducted_at = finished_at
    member.save(update_fields=["induction_assumed", "induction_completed", "inducted_at"])
    MemberChange.objects.create(
        member=member, field="induction confirmed by", new_value="the online general induction course"
    )


def _days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


def _active_since(config, now):
    return now - timedelta(days=config.vouch_active_days)


def tell_members(now=None) -> dict:
    """Tell members with an assumed induction about the course (05 §5.9). Run every 15 minutes (with the Moodle job).

    - Not told yet: currently active members (fob used within the vouching "active" window), or anyone the door has
      let in since the course was set (their next visit). Nobody else is emailed.
    - A reminder (notification only) when 3 entries or fewer are left.
    """
    from apps.billing import emails
    from apps.moodle import client
    from apps.notifications.notify import notify
    from apps.vouching.vouching import last_fob_activity

    from .models import Member

    now = now or timezone.now()
    config = SiteSettings.load()
    course = course_id(config)
    counts = {"told": 0, "reminded": 0}
    if not course:
        return counts
    link = client.course_link(course)
    since = config.general_induction_course_since or timezone.localdate(now)
    members = Member.objects.filter(induction_assumed=True, banned=False).exclude(status=Member.Status.LEFT)
    for member in members.filter(Q(induction_course_told_at__isnull=True) | Q(induction_course_warned_at__isnull=True)):
        period = grace(member, config, timezone.localdate(now))
        if period is None:
            continue
        if member.induction_course_told_at is None:
            last = last_fob_activity(member)
            visited = bool(entry_days(member, since))
            if not (visited or (last and last >= _active_since(config, now))):
                continue  # not around: they'll hear at their next visit
            notify(
                member,
                "Please complete the online general induction course: your fob will open the door on "
                f"{_days(period.left)} more before you need it.",
                kind="induction_course",
                key=f"induction-course-{course}",
                url="/account/",
            )
            emails.send(member, "members/emails/induction_course", left=period.left, course_link=link)
            member.induction_course_told_at = now
            if period.left <= WARN_AT:
                member.induction_course_warned_at = now  # the first message already says how few are left
            member.save(update_fields=["induction_course_told_at", "induction_course_warned_at"])
            counts["told"] += 1
        elif member.induction_course_warned_at is None and period.left <= WARN_AT:
            notify(
                member,
                f"Your fob will open the door on {_days(period.left)} more, then you'll need the online general "
                "induction course.",
                kind="induction_course",
                key=f"induction-course-{course}-warning",
                url="/account/",
            )
            member.induction_course_warned_at = now
            member.save(update_fields=["induction_course_warned_at"])
            counts["reminded"] += 1
    return counts

"""The online general induction course and its grace period for assumed inductions (spec 05 §5.9)."""

from datetime import datetime, time, timedelta

from django.core import mail
from django.test import TestCase
from django.utils import timezone

from apps.access import tags
from apps.access.decisions import Outcome, decide
from apps.access.models import AccessEvent, Device, KeyFob
from apps.equipment.models import TrainingCompletion
from apps.members import induction_course
from apps.members.models import Member, MemberChange
from apps.notifications.models import Notification
from apps.site_settings.models import SiteSettings

COURSE = 42
CARD = 22345600


def keyholder(email="kim@example.com", **fields):
    defaults = dict(
        given_name="Kim",
        family_name="Keyholder",
        status=Member.Status.ACTIVE,
        trusted=True,
        key_holder=True,
        photo_approved=True,
        induction_completed=True,
        inducted_at=timezone.now() - timedelta(days=400),
        email_verified_at=timezone.now(),
        induction_assumed=True,
    )
    defaults.update(fields)
    return Member.objects.create_user(email, "a-good-password", **defaults)


def days_ago(n, hour=12):
    day = timezone.localdate() - timedelta(days=n)
    return timezone.make_aware(datetime.combine(day, time(hour)))


class InductionCourseTests(TestCase):
    def setUp(self):
        self.door = Device(name="Front door", device_id="main-door", role=Device.Role.ENTRY)
        self.door.generate_api_key()
        self.door.save()

    def set_course(self, since_days_ago=20, entries=3):
        config = SiteSettings.load()
        config.general_induction_course = COURSE
        config.induction_course_entries = entries
        config.save()
        SiteSettings.objects.filter(pk=1).update(
            general_induction_course_since=timezone.localdate() - timedelta(days=since_days_ago)
        )

    def entered(self, member, *days):
        for n in days:
            AccessEvent.objects.create(member=member, kind=AccessEvent.Kind.ENTRY, occurred_at=days_ago(n))

    def tap(self, member):
        KeyFob.objects.get_or_create(member=member, card_number=CARD + member.pk)
        return decide(self.door, tags.full_tag("55", CARD + member.pk))

    # -- The door --------------------------------------------------------------------------------------------------

    def test_nothing_changes_until_the_course_is_set(self):
        member = keyholder()
        self.entered(member, 1, 2, 3, 4, 5)
        self.assertIsNone(induction_course.grace(member))
        self.assertEqual(self.tap(member).outcome, Outcome.OPEN)

    def test_setting_the_course_records_when(self):
        self.assertIsNone(SiteSettings.load().general_induction_course_since)
        config = SiteSettings.load()
        config.general_induction_course = COURSE
        config.save()
        self.assertEqual(SiteSettings.load().general_induction_course_since, timezone.localdate())
        config.general_induction_course = None
        config.save()
        self.assertIsNone(SiteSettings.load().general_induction_course_since)

    def test_the_door_refuses_after_the_grace_period(self):
        self.set_course(entries=3)
        member = keyholder()
        self.entered(member, 30, 25)  # before the course was set: not counted
        self.entered(member, 10, 5)
        self.assertEqual(induction_course.grace(member).left, 1)
        self.assertEqual(self.tap(member).outcome, Outcome.OPEN)  # the third entry
        self.assertEqual(induction_course.grace(member).left, 0)
        # The same day is the same entry; a new day is refused (4xx, like the other refusals).
        self.assertEqual(self.tap(member).outcome, Outcome.OPEN)
        AccessEvent.objects.filter(member=member, occurred_at__date=timezone.localdate()).update(
            occurred_at=days_ago(1)
        )
        decision = self.tap(member)
        self.assertEqual((decision.outcome, decision.reason), (Outcome.CHECKED_IN, "induction_course_needed"))

    def test_several_taps_on_one_day_count_once(self):
        self.set_course(entries=2)
        member = keyholder()
        for hour in (9, 12, 18):
            AccessEvent.objects.create(member=member, kind=AccessEvent.Kind.ENTRY, occurred_at=days_ago(3, hour))
        self.assertEqual(induction_course.grace(member).used, 1)
        self.assertEqual(self.tap(member).outcome, Outcome.OPEN)

    def test_check_ins_and_refusals_arent_entries(self):
        self.set_course(entries=1)
        member = keyholder()
        for kind in (AccessEvent.Kind.CHECK_IN, AccessEvent.Kind.REFUSED, AccessEvent.Kind.EXIT):
            AccessEvent.objects.create(member=member, kind=kind, occurred_at=days_ago(2))
        self.assertEqual(induction_course.grace(member).used, 0)

    def test_an_admin_can_give_more_entries(self):
        self.set_course(entries=2)
        member = keyholder(induction_extra_entries=3)
        self.entered(member, 9, 8, 7, 6)
        self.assertEqual(induction_course.grace(member).left, 1)
        self.assertEqual(self.tap(member).outcome, Outcome.OPEN)

    def test_completing_the_course_lets_them_in_and_makes_the_induction_real(self):
        self.set_course(entries=1)
        member = keyholder()
        self.entered(member, 9, 8)
        self.assertEqual(self.tap(member).reason, "induction_course_needed")
        finished = timezone.now()
        TrainingCompletion.objects.create(member=member, moodle_course_id=COURSE, completed_at=finished)
        self.assertIsNone(induction_course.grace(member))
        self.assertEqual(self.tap(member).outcome, Outcome.OPEN)
        induction_course.completed(member, finished)
        member.refresh_from_db()
        self.assertFalse(member.induction_assumed)
        self.assertEqual((member.inducted_at, member.general_induction_status), (finished, "confirmed"))
        self.assertTrue(
            MemberChange.objects.filter(member=member, new_value="the online general induction course").exists()
        )

    def test_members_inducted_the_usual_way_are_never_affected(self):
        self.set_course(entries=1)
        member = keyholder(induction_assumed=False)  # confirmed by comms long before the course
        self.entered(member, 9, 8, 7)
        self.assertIsNone(induction_course.grace(member))
        self.assertEqual(self.tap(member).outcome, Outcome.OPEN)

    def test_new_members_need_the_course_as_well_as_the_in_person_induction(self):
        self.set_course(since_days_ago=20)
        member = keyholder(induction_assumed=False, inducted_at=days_ago(5))  # confirmed after the course was set
        self.assertEqual(self.tap(member).reason, "induction_course_needed")
        TrainingCompletion.objects.create(member=member, moodle_course_id=COURSE, completed_at=timezone.now())
        self.assertEqual(self.tap(member).outcome, Outcome.OPEN)

    # -- Telling members -------------------------------------------------------------------------------------------

    def test_active_members_are_told_when_the_course_is_set_and_others_at_their_next_visit(self):
        self.set_course(since_days_ago=0, entries=10)
        active = keyholder("active@example.com")
        AccessEvent.objects.create(member=active, kind=AccessEvent.Kind.ENTRY, occurred_at=days_ago(6))
        away = keyholder("away@example.com")
        AccessEvent.objects.create(member=away, kind=AccessEvent.Kind.ENTRY, occurred_at=days_ago(200))

        self.assertEqual(induction_course.tell_members(), {"told": 1, "reminded": 0})
        self.assertEqual([m.to for m in mail.outbox], [["active@example.com"]])
        self.assertIn("10 more days", mail.outbox[0].body)
        self.assertTrue(Notification.objects.filter(member=active, kind="induction_course").exists())
        self.assertFalse(Notification.objects.filter(member=away).exists())

        # Running again tells nobody twice; the member who's away hears when they next come in.
        self.assertEqual(induction_course.tell_members(), {"told": 0, "reminded": 0})
        self.assertEqual(self.tap(away).outcome, Outcome.OPEN)
        self.assertEqual(induction_course.tell_members(), {"told": 1, "reminded": 0})
        self.assertEqual(mail.outbox[-1].to, ["away@example.com"])
        self.assertIn("9 more days", mail.outbox[-1].body)

    def test_a_reminder_when_three_entries_are_left(self):
        self.set_course(entries=5)
        member = keyholder()
        self.entered(member, 9)
        induction_course.tell_members()
        self.assertEqual(len(mail.outbox), 1)
        self.entered(member, 8)
        self.assertEqual(induction_course.tell_members(), {"told": 0, "reminded": 1})  # 3 left
        self.assertEqual(induction_course.tell_members(), {"told": 0, "reminded": 0})  # only once
        self.assertEqual(len(mail.outbox), 1)  # the reminder is a notification, not an email
        self.assertEqual(Notification.objects.filter(member=member, kind="induction_course").count(), 2)

    def test_members_who_have_left_or_are_banned_are_never_told(self):
        self.set_course(since_days_ago=0)
        for i, fields in enumerate([{"status": Member.Status.LEFT}, {"banned": True}]):
            member = keyholder(f"m{i}@example.com", **fields)
            AccessEvent.objects.create(member=member, kind=AccessEvent.Kind.ENTRY, occurred_at=days_ago(1))
        self.assertEqual(induction_course.tell_members(), {"told": 0, "reminded": 0})
        self.assertEqual(mail.outbox, [])

    def test_no_course_no_messages(self):
        member = keyholder()
        self.entered(member, 1)
        self.assertEqual(induction_course.tell_members(), {"told": 0, "reminded": 0})

    # -- The account page ------------------------------------------------------------------------------------------

    def test_the_account_page_shows_the_entries_left(self):
        self.set_course(entries=4)
        member = keyholder()
        self.entered(member, 3)
        self.client.force_login(member)
        response = self.client.get("/account/")
        self.assertContains(response, "Online general induction course")
        self.assertContains(response, "3 more days")

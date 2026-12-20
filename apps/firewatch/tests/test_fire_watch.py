"""The fire watch after hot work (spec 05 §5.11): the node's reports, the check, exit taps, breaches and timeouts."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.access import tags
from apps.access.models import Device, KeyFob
from apps.access.tests.test_api_v2 import V2TestCase
from apps.equipment.models import OfflineEvent
from apps.equipment.tests.helpers import member
from apps.notifications.models import Notification

from .. import rules
from ..models import FireWatch, HotWorkEvent, HotWorkSource

HOUR = timedelta(minutes=60)


def unix(moment):
    return int(moment.timestamp())


class FireWatchTestCase(V2TestCase):
    def setUp(self):
        super().setUp()
        self.node = self.make_device("metal-shop", Device.Role.FIRE_WATCH)
        HotWorkSource.objects.create(
            device=self.node, source="welder-1", name="MIG welder", current_threshold_amps=Decimal("2.50")
        )
        self.door = self.make_device("main-door", Device.Role.ENTRY)
        self.exit = self.make_device("exit-node", Device.Role.EXIT)
        self.safety = member(given_name="Sam")
        Group.objects.get_or_create(name=rules.FIRE_SAFETY_ROLE)[0].user_set.add(self.safety)

    def fob_for(self, who, card):
        KeyFob.objects.create(member=who, tag_id=tags.full_tag("70", card))
        return str(card)

    def report(self, event, source="welder-1", at=None):
        body = {"event": event, "source": source}
        if at is not None:
            body["at"] = unix(at)
        return self.call(self.node, "hot-work", body)

    def ended_ago(self, minutes):
        """A welder that stopped `minutes` ago."""
        now = timezone.now()
        self.report("started", at=now - timedelta(minutes=minutes + 20))
        self.report("ended", at=now - timedelta(minutes=minutes))
        return FireWatch.objects.get()

    def notices(self, kind):
        return Notification.objects.filter(kind=kind)


class HotWorkTests(FireWatchTestCase):
    def test_a_welder_starts_and_ends_a_watch(self):
        body = self.report("started").json()
        self.assertTrue(body["recorded"])
        self.assertEqual(body["fire_watch"]["state"], "hot_work")
        self.assertEqual(body["fire_watch"]["sources"], ["MIG welder"])
        ended = timezone.now().replace(microsecond=0)
        watch = self.report("ended", at=ended).json()["fire_watch"]
        self.assertEqual(watch["state"], "watching")
        self.assertEqual(watch["check_due_at"], unix(ended + HOUR))
        self.assertEqual(HotWorkEvent.objects.count(), 2)

    def test_the_button_starts_one_and_each_press_or_weld_restarts_the_hour(self):
        now = timezone.now().replace(microsecond=0)
        self.report("button", source="", at=now - timedelta(minutes=30))
        self.report("ended", at=now - timedelta(minutes=10))
        watch = FireWatch.objects.get()
        self.assertEqual(watch.check_due_at, now - timedelta(minutes=10) + HOUR)
        self.assertEqual(rules.payload(watch)["sources"], ["hot work button", "MIG welder"])

    def test_a_resent_report_is_recorded_once(self):
        at = timezone.now() - timedelta(minutes=1)
        self.assertTrue(self.report("button", source="", at=at).json()["recorded"])
        self.assertFalse(self.report("button", source="", at=at).json()["recorded"])
        self.assertEqual(HotWorkEvent.objects.count(), 1)

    def test_a_late_report_of_an_hour_already_over_starts_nothing(self):
        self.report("ended", at=timezone.now() - timedelta(hours=2))
        self.assertFalse(FireWatch.objects.exists())
        self.assertEqual(HotWorkEvent.objects.get().watch, None)

    def test_the_node_is_told_its_sources_and_the_watch_when_it_checks_in(self):
        body = self.call(self.node, "check-in", {"event": "heartbeat"}).json()
        self.assertEqual(
            body["hot_work"],
            {
                "watch_minutes": 60,
                "sources": [{"source": "welder-1", "name": "MIG welder", "current_threshold_amps": "2.50"}],
            },
        )
        self.assertIsNone(body["fire_watch"])

    def test_only_the_node_reports_hot_work_and_it_isnt_a_door(self):
        self.assertEqual(self.call(self.exit, "hot-work", {"event": "button"}).status_code, 409)
        self.assertEqual(self.report("melted").status_code, 400)
        self.assertEqual(self.report("started", source="").status_code, 400)
        self.assertEqual(self.call(self.node, "occupancy", method="get").status_code, 409)
        response = self.client.post(
            "/acs/activity",
            {"device": "metal-shop", "tagId": "700012D68733"},
            content_type="application/json",
            headers={"ApiKey": self.keys["metal-shop"]},
        )
        self.assertEqual(response.status_code, 409)

    def test_anyone_with_a_fob_is_in_the_nodes_offline_list(self):
        self.fob_for(member(), 4242)  # not a keyholder
        fobs = self.call(self.node, "allowed-fobs", method="get").json()["fobs"]
        self.assertEqual([f["card"] for f in fobs], ["0000004242"])

    def test_the_watch_for_screens_with_an_etag(self):
        self.report("started")
        response = self.call(self.exit, "fire-watch", method="get")
        self.assertEqual(response.json()["fire_watch"]["state"], "hot_work")
        again = self.call(self.exit, "fire-watch", method="get", **{"If-None-Match": response["ETag"]})
        self.assertEqual(again.status_code, 304)
        self.assertIn("fire_watch", self.call(self.exit, "occupancy", method="get").json())


class CheckTests(FireWatchTestCase):
    def test_a_tap_before_the_check_notes_who_is_doing_the_hot_work(self):
        self.assertEqual(
            self.call(self.node, "access", {"card": self.fob_for(member(), 11)}).json()["reason"], "no_watch"
        )
        self.ended_ago(10)
        kim = member(given_name="Kim")
        body = self.call(self.node, "access", {"card": self.fob_for(kim, 12)}).json()
        self.assertEqual((body["allowed"], body["reason"]), (True, "hot_work_noted"))
        self.assertEqual(body["fire_watch"]["hot_work_by"], kim.display_name)
        body = self.call(self.node, "access", {"card": self.fob_for(member(), 13)}).json()
        self.assertEqual((body["allowed"], body["reason"]), (False, "too_early"))

    def test_anyone_can_do_the_check_by_fob_once_its_due(self):
        watch = self.ended_ago(61)
        visitor = member(status="left")  # anyone (decided 2026-12-20)
        body = self.call(self.node, "access", {"card": self.fob_for(visitor, 14)}).json()
        self.assertEqual((body["allowed"], body["reason"]), (True, "fire_check_recorded"))
        watch.refresh_from_db()
        self.assertEqual((watch.ended_how, watch.ended_by), ("fob", visitor))
        self.assertIsNone(self.call(self.exit, "fire-watch", method="get").json()["fire_watch"])

    def test_on_the_website(self):
        who = member()
        self.client = self.client_class()  # a browser, with its CSRF token handled
        self.client.force_login(who)
        self.assertNotContains(self.client.get("/fire-watch/"), "Fire check done")
        self.ended_ago(30)
        self.assertContains(self.client.get("/fire-watch/"), "Someone must stay until the fire check")
        self.client.post("/fire-watch/", {"looked": "1"})
        self.assertIsNone(FireWatch.objects.get().ended_at)  # too early

        FireWatch.objects.update(check_due_at=timezone.now() - timedelta(minutes=1))
        self.assertContains(self.client.get("/"), "Fire check due now", status_code=200)
        self.client.post("/fire-watch/", {})  # the box isn't ticked
        self.assertIsNone(FireWatch.objects.get().ended_at)
        response = self.client.post("/fire-watch/", {"looked": "1"})
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        watch = FireWatch.objects.get()
        self.assertEqual((watch.ended_how, watch.ended_by), ("website", who))


class ExitTests(FireWatchTestCase):
    def setUp(self):
        super().setUp()
        self.kim, kim_fob = self.keyholder(card=2001, given_name="Kim")
        self.kim_card = "2001"

    def test_a_tap_out_once_the_check_is_due_ends_the_watch(self):
        watch = self.ended_ago(61)
        body = self.call(self.exit, "access", {"card": self.kim_card}).json()
        self.assertEqual((body["reason"], body["fire_check"], body["fire_watch"]), ("checked_out", "recorded", None))
        watch.refresh_from_db()
        self.assertEqual((watch.ended_how, watch.ended_by), ("exit", self.kim))

    def test_the_last_one_out_before_the_check_is_a_breach(self):
        ash, _ = self.keyholder(card=2002, given_name="Ash")
        self.call(self.door, "access", {"card": self.kim_card})
        self.call(self.door, "access", {"card": "2002"})
        self.ended_ago(20)

        body = self.call(self.exit, "access", {"card": self.kim_card}).json()
        self.assertEqual((body["fire_check"], body["in_space"]), (None, 1))  # Ash is still in
        self.assertEqual(body["fire_watch"]["state"], "watching")
        body = self.call(self.exit, "access", {"card": "2002"}).json()
        self.assertEqual((body["fire_check"], body["in_space"]), ("left_empty", 0))

        watch = FireWatch.objects.get()
        self.assertEqual(watch.left_empty_by, ash)
        told = self.notices("fire_watch_left_empty")
        self.assertEqual({n.member for n in told}, {self.safety})
        self.assertIn(f"the last person ({ash.display_name}) left at", told.get().message)
        self.assertIn("40 minutes before the fire check was due", told.get().message)
        self.assertIn("(MIG welder)", told.get().message)
        self.assertIsNone(watch.ended_at)  # still checkable

        # Giving up on it later doesn't tell anyone again: the breach was reported.
        FireWatch.objects.update(check_due_at=timezone.now() - timedelta(hours=4))
        self.assertEqual(rules.expire_overdue(), 1)
        self.assertFalse(self.notices("fire_watch_timed_out").exists())


class TimeoutTests(FireWatchTestCase):
    def test_nobody_checked_the_fire_safety_role_is_told(self):
        self.ended_ago(60 + 181)
        out = call_command("check_devices", stdout=open("/dev/null", "w"))
        self.assertIsNone(out)
        watch = FireWatch.objects.get()
        self.assertEqual(watch.ended_how, "timed_out")
        self.assertEqual(watch.ended_at, watch.check_due_at + timedelta(minutes=180))
        self.assertIn("Fire watch not confirmed", self.notices("fire_watch_timed_out").get().message)

    def test_a_check_done_offline_still_counts_after_the_timeout(self):
        watch = self.ended_ago(60 + 200)
        rules.expire_overdue()
        card = self.fob_for(member(), 15)
        checked = timezone.now() - timedelta(minutes=150)  # 50 minutes after it was due
        body = self.call(
            self.node,
            "offline-events",
            {
                "events": [
                    {"id": "a1", "type": "fire_check", "card": card, "occurred_at": unix(checked)},
                    {"id": "a2", "type": "door", "card": card, "occurred_at": unix(checked), "allowed": True},
                    {"id": "a3", "type": "hot_work", "event": "button", "occurred_at": unix(timezone.now())},
                ]
            },
        ).json()
        self.assertEqual([r["result"] for r in body["results"]], ["fire_check_recorded", "invalid", "recorded"])
        watch.refresh_from_db()
        self.assertEqual(watch.ended_how, "fob")
        self.assertEqual(FireWatch.objects.filter(ended_at__isnull=True).count(), 1)  # the new press
        self.assertEqual(OfflineEvent.objects.count(), 3)

    def test_hot_work_stuck_on_for_a_day_is_given_up(self):
        self.report("started", at=timezone.now() - timedelta(hours=25))
        self.assertEqual(rules.expire_overdue(), 1)


class SettingsTests(TestCase):
    def test_the_hour_is_a_setting(self):
        from apps.site_settings.models import SiteSettings

        config = SiteSettings.load()
        self.assertEqual((config.fire_watch_minutes, config.fire_watch_give_up_minutes), (60, 180))

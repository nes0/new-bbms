"""Installing the members' site as an app (apps/core/pwa.py)."""

from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from apps.members.models import Member
from apps.site_settings.models import SiteSettings


class InstallableAppTests(TestCase):
    def test_manifest_names_the_space_and_lists_icons_that_exist(self):
        config = SiteSettings.load()
        config.space_name = "Test Space"
        config.save()
        response = self.client.get(reverse("manifest"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/manifest+json")
        data = response.json()
        self.assertEqual(data["short_name"], "Test Space")
        self.assertEqual(data["display"], "standalone")
        self.assertEqual(data["start_url"], "/")
        sizes = {(icon["sizes"], icon["purpose"]) for icon in data["icons"]}
        self.assertEqual(sizes, {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")})
        for name in ("icon-192", "icon-512", "icon-maskable-512"):
            self.assertIsNotNone(finders.find(f"img/{name}.png"), name)
            # With DEBUG off the URL has a hash in it (icon-192.1a2b3c.png).
            self.assertTrue(any(icon["src"].startswith(f"/static/img/{name}.") for icon in data["icons"]), name)

    def test_service_worker_is_served_from_the_root_and_never_cached_by_the_browser(self):
        response = self.client.get("/sw.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/javascript")
        self.assertIn("no-cache", response["Cache-Control"])
        script = response.content.decode()
        self.assertIn('const OFFLINE = "/offline/"', script)
        self.assertRegex(script, r'const CACHE = "bbms-offline-[0-9a-f]{12}"')

    def test_service_worker_caches_no_pages(self):
        # Only the offline page goes in its cache: nothing private stays on a shared phone, and deploys show at once.
        script = self.client.get("/sw.js").content.decode()
        self.assertEqual(script.count("cache.add("), 1)
        self.assertNotIn("cache.put(", script)

    def test_offline_page_says_nothing_about_who_is_signed_in(self):
        member = Member.objects.create_user("kim@example.com", "a-good-password", given_name="Kim", family_name="K")
        self.client.force_login(member)
        response = self.client.get(reverse("offline"))
        self.assertContains(response, "You're offline")
        self.assertNotContains(response, "Kim")
        self.assertNotContains(response, "kim@example.com")

    def test_these_need_no_sign_in(self):
        for url in (reverse("manifest"), "/sw.js", reverse("offline")):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_every_page_links_the_manifest_and_the_install_script(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, f'<link rel="manifest" href="{reverse("manifest")}">', html=False)
        self.assertContains(response, "install_app")
        self.assertContains(response, 'name="theme-color"')

    def test_home_page_offers_installing_to_members_only(self):
        self.assertNotContains(self.client.get(reverse("home")), 'id="install-app"')
        member = Member.objects.create_user("kim@example.com", "a-good-password", given_name="Kim", family_name="K")
        self.client.force_login(member)
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'id="install-app"')
        self.assertContains(response, "Add to Home Screen")

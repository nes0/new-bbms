from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.core import markup
from apps.members.models import Member


class CorePageTests(TestCase):
    def test_health_check_reports_ok(self):
        response = self.client.get(reverse("healthz"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    @override_settings(SECURE_SSL_REDIRECT=True)
    def test_health_check_is_not_redirected_to_https(self):
        # The platform's health check comes over plain HTTP; every other page is redirected.
        self.assertEqual(self.client.get(reverse("healthz")).status_code, 200)
        self.assertEqual(self.client.get(reverse("home")).status_code, 301)

    @override_settings(ALLOWED_HOSTS=["bbms.example.com"])
    def test_health_check_answers_the_platform_calling_by_ip_address(self):
        # App Platform's health check sends the container's internal address as the host.
        self.assertEqual(self.client.get("/healthz", HTTP_HOST="10.244.0.7:8080").status_code, 200)
        self.assertEqual(self.client.get("/", HTTP_HOST="10.244.0.7:8080").status_code, 400)

    def test_home_page_for_visitors(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Log in")

    def test_home_page_shows_member_status(self):
        member = Member.objects.create_user("kim@example.com", "a-good-password", given_name="Kim", family_name="K")
        self.client.force_login(member)
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Setting up")

    def test_login_page_and_login(self):
        Member.objects.create_user("kim@example.com", "a-good-password", given_name="Kim", family_name="K")
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)
        response = self.client.post(reverse("login"), {"username": "kim@example.com", "password": "a-good-password"})
        self.assertRedirects(response, reverse("home"))

    def test_admin_requires_staff(self):
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 302)


class BrandingTests(TestCase):
    def test_every_page_has_the_logo_linking_home(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, f'href="{reverse("home")}"><span class="logo" role="img"')
        self.assertIn('url("../img/logo-ink.png")', open(finders.find("css/site.css")).read())

    def test_login_and_join_pages_have_the_backdrop_but_others_do_not(self):
        self.assertContains(self.client.get(reverse("login")), 'class="backdrop"')
        self.assertContains(self.client.get(reverse("members:register")), 'class="backdrop"')
        self.assertNotContains(self.client.get(reverse("home")), "backdrop")

    def test_pages_link_the_favicon(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'rel="icon" href="/static/img/favicon.svg"')
        self.assertContains(response, 'rel="apple-touch-icon"')

    def test_the_logo_and_backdrop_files_are_in_the_static_folder(self):
        for name in (
            "logo.png",
            "logo-ink.png",
            "login-backdrop.jpg",
            "favicon.svg",
            "favicon.ico",
            "apple-touch-icon.png",
        ):
            self.assertIsNotNone(finders.find(f"img/{name}"), name)


class MarkupTests(SimpleTestCase):
    """Markdown typed into the site (core/markup.py) can't inject HTML or script links."""

    def test_formatting_works(self):
        html = markup.to_html("# Plan\n\n- **one**\n- [two](https://example.com/x)\n\n<https://example.org>")
        self.assertIn("<strong>one</strong>", html)
        self.assertIn('<a href="https://example.com/x" rel="nofollow noopener">two</a>', html)
        self.assertIn('href="https://example.org"', html)

    def test_html_and_unsafe_links_are_removed(self):
        for text, banned in (
            ("<script>alert(1)</script>", "<script"),
            ("<div onclick=x>hi</div>", "<div"),
            ("a <img src=x onerror=alert(1)> b", "<img"),
            ("[x](javascript:alert(1))", "javascript:"),
            ("[x](JaVa\nScRiPt:alert(1))", "alert"),
            ("![x](data:text/html,hi)", "data:"),
            ("[x](//evil.example/)", "evil"),
        ):
            self.assertNotIn(banned, markup.to_html(text).lower(), text)


class HeaderLinkTests(TestCase):
    """Every link in the header and footer opens for whoever is shown it (no "Not found" for someone setting up)."""

    def links(self, member):
        import re

        self.client.force_login(member)
        html = self.client.get(reverse("home")).content.decode()
        nav = re.search(r"<nav>(.*?)</nav>", html, re.S).group(1) + re.search(r"<footer.*?</footer>", html, re.S)[0]
        return re.findall(r'href="([^"]+)"', nav)

    def test_links_work_for_each_kind_of_member(self):
        from apps.equipment.tests.helpers import member as make_member

        for status, members_pages in (
            (Member.Status.SETTING_UP, False),
            (Member.Status.ACTIVE, True),
            (Member.Status.SUSPENDED, True),  # as legacy: suspended members still see the members' pages
        ):
            with self.subTest(status=status):
                links = self.links(make_member(status=status))
                self.assertEqual(reverse("equipment:index") in links, members_pages)
                self.assertEqual(reverse("feedback") in links, members_pages)
                for link in links:
                    self.assertLess(self.client.get(link).status_code, 400, link)

    def test_public_directory_is_offered_to_someone_setting_up(self):
        from apps.equipment.tests.helpers import member as make_member
        from apps.site_settings.models import SiteSettings

        config = SiteSettings.load()
        config.public_member_directory = True
        config.save()
        links = self.links(make_member(status=Member.Status.SETTING_UP))
        self.assertIn(reverse("profiles:directory"), links)
        self.assertNotIn(reverse("proposals:index"), links)


class ThemeTests(TestCase):
    def setUp(self):
        self.member = Member.objects.create_user(
            "kim@example.com", "a-good-password", given_name="Kim", family_name="K"
        )
        self.client.force_login(self.member)

    def test_dark_black_and_lime_unless_another_is_chosen(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'data-theme="night" data-mode="dark"')
        self.assertContains(response, 'name="theme" value="night" aria-pressed="true"')
        self.assertContains(response, 'name="theme" value="forest" aria-pressed="false"')
        self.assertContains(response, 'name="mode" value="dark" aria-pressed="true"')
        self.assertContains(response, 'name="mode" value="auto" aria-pressed="false"')

    def test_the_choice_is_kept_on_the_member_and_returns_to_the_page(self):
        response = self.client.post(reverse("set_theme"), {"theme": "forest", "next": "/resources/"})
        self.assertRedirects(response, "/resources/", fetch_redirect_response=False)
        self.client.post(reverse("set_theme"), {"mode": "auto", "next": "/"})
        self.member.refresh_from_db()
        self.assertEqual((self.member.theme, self.member.colour_mode), ("forest", "auto"))
        self.assertNotIn("theme", self.client.cookies)  # kept server side, so it follows them to any browser
        self.assertContains(self.client.get(reverse("resources")), 'data-theme="forest" data-mode="auto"')
        self.assertContains(self.client.get(reverse("home")), '<html lang="en-GB" data-mode="auto">')

    def test_the_old_cookie_is_used_until_a_choice_is_saved(self):
        self.client.cookies["theme"] = "forest"
        self.assertContains(self.client.get(reverse("home")), 'data-theme="forest"')
        self.client.post(reverse("set_theme"), {"mode": "light"})
        self.member.refresh_from_db()
        self.assertEqual((self.member.theme, self.member.colour_mode), ("forest", "light"))

    def test_unknown_choices_and_other_sites_are_ignored(self):
        response = self.client.post(
            reverse("set_theme"), {"theme": "<script>", "mode": "neon", "next": "https://evil.example/"}
        )
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)
        self.member.refresh_from_db()
        self.assertEqual((self.member.theme, self.member.colour_mode), ("", ""))
        self.client.cookies["theme"] = "<script>"
        self.assertContains(self.client.get(reverse("home")), 'data-theme="night"')

    def test_only_a_post_changes_the_theme(self):
        self.assertEqual(self.client.get(reverse("set_theme")).status_code, 405)

    def test_visitors_get_the_default(self):
        self.client.logout()
        self.assertContains(self.client.get(reverse("login")), 'data-theme="night" data-mode="dark"')

    def test_every_theme_has_light_and_dark_colours_in_the_stylesheet(self):
        from apps.core import themes

        css = open(finders.find("css/site.css")).read()
        for key in themes.THEMES:
            block = css[css.index(f'body[data-theme="{key}"] {{') :]
            block = block[: block.index("}")]
            for line in block.split(";"):
                if ":" in line and "--" in line:
                    self.assertIn("light-dark(", line, f"{key}: {line.strip()}")
        for mode in themes.MODES:
            self.assertIn(f'[data-mode="{mode}"] {{ color-scheme:', css)


class HtmxLoginTests(TestCase):
    def test_a_part_of_a_page_that_refreshes_after_logging_out_sends_the_whole_page_to_log_in(self):
        response = self.client.get(
            reverse("access:in-now"),
            headers={"HX-Request": "true", "HX-Current-URL": "https://bbms.example.com/activity/?date=2026-12-04"},
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], f"{reverse('login')}?next=/activity/%3Fdate%3D2026-12-04")

    def test_ordinary_requests_are_still_redirected(self):
        response = self.client.get(reverse("access:in-now"))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("HX-Redirect", response)

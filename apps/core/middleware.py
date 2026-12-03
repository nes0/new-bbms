"""Middleware of the core app: the health check, and the shadow site's door."""

from urllib.parse import quote

from django.conf import settings
from django.http import HttpResponseForbidden, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.urls import reverse

from apps.core.views import healthz


def health_check(get_response):
    """
    `/healthz` is answered here, first, so App Platform's health check works: it calls the container by its internal
    IP address over plain HTTP, which the host check (ALLOWED_HOSTS) and the HTTPS redirect would otherwise refuse.
    The answer says only whether the database is reachable.
    """

    def middleware(request):
        if request.path == "/healthz":
            return healthz(request)
        return get_response(request)

    return middleware


# Open to anyone on the shadow site: logging in, static files, and what the live server mirrors to it (the devices'
# requests and GoCardless's webhooks, 08 §8.3 layer 4), whose answers nobody sees.
SHADOW_OPEN_PATHS = (
    "/static/",
    "/accounts/login/",
    "/accounts/logout/",
    "/accounts/two-factor/",
    "/admin/login/",
    "/acs/",
    "/api/devices/",
    "/gocardless/webhook",
)


def shadow_site_admins_only(get_response):
    """
    The shadow site holds real members' data (a nightly copy of the live site, 08 §8.3), so only admins (who may use
    the admin site) can see its pages. Anyone else is sent to log in, or told no. Does nothing on any other site.
    """

    def middleware(request):
        if not settings.SHADOW_SITE or request.path.startswith(SHADOW_OPEN_PATHS) or request.user.is_staff:
            return get_response(request)
        if not request.user.is_authenticated:
            return HttpResponseRedirect(f"{reverse('login')}?next={quote(request.get_full_path())}")
        return HttpResponseForbidden(
            "<!doctype html><title>Shadow site</title><p>This is the shadow site, a copy of the live data for checking "
            'the new system. Only admins can use it. <form method="post" action="/accounts/logout/">'
            f'<input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">'
            "<button>Log out</button></form>"
        )

    return middleware

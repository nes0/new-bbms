"""Installing the members' site on a phone's home screen (a Progressive Web App).

Three things make it installable: a web app manifest (name, icons, colours), a service worker, and the icons in
static/img. The service worker deliberately caches **no pages**: every page comes from the server as before, so a
deploy shows at once and nothing private stays on a shared phone. It only keeps a plain "you're offline" page, shown
when a page can't be reached. Static files need no help from it: their names change with each deploy and browsers
already keep them.

On Android, Chrome offers to install the site; the home page shows an "Install the app" button when it can. On an
iPhone or iPad the home page explains "Share, then Add to Home Screen" instead (Apple doesn't let a site offer it).
"""

import hashlib

from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET

from apps.site_settings.models import SiteSettings

from . import themes

OFFLINE_URL = "/offline/"


def _colours():
    """The default theme's dark background: the colour of the app's title bar and its splash screen."""
    return themes.THEMES[themes.DEFAULT][1][0]


@require_GET
@cache_control(max_age=3600, public=True)
def manifest(request):
    name = SiteSettings.load().space_name
    colour = _colours()
    data = {
        "id": "/",
        "name": f"{name} members",
        "short_name": name,
        "description": f"The {name} members' site",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": colour,
        "theme_color": colour,
        "icons": [
            {"src": static("img/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": static("img/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {
                "src": static("img/icon-maskable-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
    }
    return JsonResponse(data, content_type="application/manifest+json")


@require_GET
@cache_control(no_cache=True)
def service_worker(request):
    """Served from the root, not /static/, so it can look after every page of the site. Its version is a hash of
    what it serves, so a change to it or to the offline page replaces the old copy on members' phones."""
    name = SiteSettings.load().space_name
    offline = render_to_string("core/offline.html", {"SITE_NAME": name})
    context = {"offline_url": OFFLINE_URL, "site_name": name, "icon_url": static("img/icon-192.png")}
    script = render_to_string("core/sw.js", {**context, "version": ""})
    version = hashlib.sha256((script + offline).encode()).hexdigest()[:12]
    script = render_to_string("core/sw.js", {**context, "version": version})
    return HttpResponse(script, content_type="text/javascript")


@require_GET
def offline(request):
    """The page the service worker keeps for when there's no connection. It never shows anything about the viewer:
    it's saved on the phone whoever is signed in."""
    return render(request, "core/offline.html", {"SITE_NAME": SiteSettings.load().space_name})

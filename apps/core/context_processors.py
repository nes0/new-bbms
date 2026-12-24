from django.conf import settings

from apps.core import themes
from apps.site_settings.models import SiteSettings


def site(request):
    """Values every template can use. The space name is an admin setting (02 §2.8).

    IS_MEMBER: whether the members' pages (directory, who's in, equipment, proposals, stats, feedback) are open to
    the viewer, so the header doesn't offer links that would say "Not found" (e.g. to someone still setting up).
    """
    from apps.profiles.views import is_member

    config = SiteSettings.load()
    user = getattr(request, "user", None)
    member = bool(user and is_member(user))
    return {
        "THEME": themes.current(request),
        "THEME_MODE": themes.current_mode(request),
        "THEME_BAR": themes.bar_colours(themes.current(request)),
        "THEMES": themes.THEMES,
        "THEME_MODES": themes.MODES,
        "SITE_NAME": config.space_name,
        "DEMO_SITE": settings.DEMO_SITE,
        "SHADOW_SITE": settings.SHADOW_SITE,
        "IS_MEMBER": member,
        "SHOW_DIRECTORY": member or bool(user and user.is_authenticated and config.public_member_directory),
    }

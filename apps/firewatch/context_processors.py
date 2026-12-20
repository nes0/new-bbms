from django.utils import timezone

from . import rules


def fire_watch(request):
    """The banner every page shows logged-in members while a fire watch runs (05 §5.11)."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated):
        return {}
    now = timezone.now()
    watch = rules.open_watch(now)
    current = rules.state(watch, now)
    if current is None:
        return {}
    return {"FIRE_WATCH": {"state": current, "watch": watch}}

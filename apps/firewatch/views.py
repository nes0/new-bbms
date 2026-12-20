"""The fire check on the website (spec 05 §5.11): anyone logged in can record it once it's due."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from . import rules


@login_required
def fire_check(request):
    now = timezone.now()
    if request.method == "POST":
        if not request.POST.get("looked"):
            messages.error(request, "Tick the box to say you've looked round the metal shop and the space.")
            return redirect("firewatch:check")
        result, watch = rules.check_on_website(request.user, now)
        if result == rules.RECORDED:
            messages.success(request, "Thanks: the fire check is recorded.")
            return redirect("home")
        if result == rules.TOO_EARLY:
            messages.error(request, "Too early: the fire check isn't due yet.")
        else:
            messages.info(request, "There's no fire check to do now.")
        return redirect("firewatch:check")
    watch = rules.open_watch(now)
    return render(
        request,
        "firewatch/check.html",
        {"watch": watch, "state": rules.state(watch, now), "sources": rules.payload_sources(watch) if watch else []},
    )

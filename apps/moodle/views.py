"""The member's online training page (spec 06 §6.12, "Linking equipment to courses")."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.equipment.models import Equipment, Induction, TrainingCompletion
from apps.equipment.pages import training_state
from apps.members import induction_course

from . import client, completion

PAUSE_SECONDS = 30  # between "check now" presses for one course: courtesy to Moodle


@login_required
def training(request):
    """Every course BBMS knows about, the machines it unlocks, and whether the member has finished it."""
    member = request.user
    courses = {}
    for equipment in Equipment.objects.filter(moodle_course_id__isnull=False, archived=False).order_by("name"):
        courses.setdefault(equipment.moodle_course_id, []).append(equipment)
    done = {
        row.moodle_course_id: row for row in TrainingCompletion.objects.filter(member=member, cleared_at__isnull=True)
    }
    trained = {
        induction.category for induction in Induction.objects.filter(member=member, paid=True, trained_at__isnull=False)
    }
    rows = [
        {
            "course_id": course_id,
            "machines": machines,
            "link": client.course_link(course_id),
            "completion": done.get(course_id),
            "signed_off": any(machine.induction_key in trained for machine in machines),
            "kept": any(training_state(member, machine).course_kept for machine in machines),
        }
        for course_id, machines in sorted(courses.items())
    ]
    return render(request, "moodle/training.html", {"rows": rows, "can_check": client.enabled()})


def _back(request):
    """Back to the page the button was on (the training page, or a machine's page), if it's one of ours."""
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect("moodle:training")


@login_required
@require_POST
def check_now(request, course_id):
    """ "I've finished the course, check now", from the training page or a machine's page."""
    general = course_id == induction_course.course_id()
    if not general and not Equipment.objects.filter(moodle_course_id=course_id, archived=False).exists():
        messages.error(request, "That isn't one of our online courses.")
        return _back(request)
    if not client.enabled():
        messages.error(request, "We can't check online courses at the moment. Please ask a trainer.")
        return _back(request)
    if not cache.add(f"moodle-check:{request.user.pk}:{course_id}", 1, PAUSE_SECONDS):
        messages.info(request, "We've only just checked. Please wait half a minute and try again.")
        return _back(request)
    outcome = completion.check(request.user, course_id)
    text = {
        completion.COMPLETED: (messages.success, "Well done: we've recorded that you've finished the course."),
        completion.ALREADY: (messages.info, "We already have that you've finished the course."),
        completion.NOT_YET: (messages.info, "Moodle doesn't show the course as finished yet."),
        completion.NO_ACCOUNT: (
            messages.info,
            'Moodle doesn\'t know you yet. Log in there with "Log in with BBMS", then take the course.',
        ),
        completion.NOT_ENROLLED: (
            messages.info,
            'You haven\'t joined the course in Moodle yet. Open the course there, press "Enrol me", then take it.',
        ),
        completion.UNAVAILABLE: (messages.error, "We couldn't reach Moodle just now. Please try again later."),
        completion.REFUSED: (
            messages.error,
            "Moodle couldn't tell us about that course. Try again later, or tell a trainer if it keeps happening.",
        ),
    }[outcome]
    text[0](request, text[1])
    return _back(request)

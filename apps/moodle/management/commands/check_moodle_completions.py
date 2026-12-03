from django.core.management.base import BaseCommand

from apps.members import induction_course
from apps.moodle import client, completion


class Command(BaseCommand):
    help = "Ask Moodle whether members waiting for sign-off have finished their courses. Every 15 minutes (06 §6.12)."

    def handle(self, *args, **options):
        # The general induction course's messages (05 §5.9): members active now, or back for their next visit.
        told = induction_course.tell_members()
        if told["told"] or told["reminded"]:
            self.stdout.write(f"General induction course: told {told['told']}, reminded {told['reminded']}.")
        if not client.enabled():
            self.stdout.write("Moodle isn't set up (its address in Settings, and MOODLE_TOKEN): nothing to check.")
            return
        summary = completion.check_waiting()
        self.stdout.write(
            f"Checked {summary.checked} member(s); {summary.completed} finished their course."
            + (" Moodle couldn't be reached." if summary.unavailable else "")
        )

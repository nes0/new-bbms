from django.core.management.base import BaseCommand

from apps.access.monitoring import check_devices
from apps.firewatch.rules import expire_overdue


class Command(BaseCommand):
    help = (
        "Tell the acs team about monitored devices that have gone quiet (spec 05 §5.5), and end fire watches nobody "
        "checked in time (05 §5.11). Runs every 15 minutes."
    )

    def handle(self, *args, **options):
        self.stdout.write(f"Told {check_devices()} people about quiet devices.")
        self.stdout.write(f"Ended {expire_overdue()} fire watch(es) nobody checked.")

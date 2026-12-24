"""Make a key for phone and browser notifications (WEB_PUSH_PRIVATE_KEY, apps/notifications/push.py)."""

from django.core.management.base import BaseCommand

from apps.notifications import push


class Command(BaseCommand):
    help = "Print a new WEB_PUSH_PRIVATE_KEY (a secret: put it straight into the site's private settings)."

    def handle(self, *args, **options):
        self.stdout.write(push.new_private_key())

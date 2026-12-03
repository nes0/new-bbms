"""
The shadow site's nightly job (spec 08 §8.3): replace this site's data with the newest copy of the live legacy data.

    python manage.py refresh_shadow                 # the newest dump from the bucket
    python manage.py refresh_shadow --file F.p7m    # a dump on disk (encrypted, as uploaded)

Runs only on the shadow site (SHADOW_SITE=True). Everything is replaced in one transaction: if the import fails,
yesterday's copy stays. Proofs of identity aren't in legacy, so none are ever copied. With SHADOW_PHOTOS_FROM
set, members' and equipment photos and expense receipts are copied too (only new or changed files are uploaded).
"""

import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.legacy import shadow

STALE_AFTER = timedelta(hours=30)  # a dump older than this means last night's upload didn't happen


class Command(BaseCommand):
    help = "Shadow site only: replace all data with the newest copy of the live legacy database."

    def add_arguments(self, parser):
        parser.add_argument("--file", help="Use this encrypted dump instead of the newest one in the bucket.")

    def handle(self, *args, **options):
        if not settings.SHADOW_SITE:
            raise CommandError("This replaces every row in the database: it only runs on the shadow site.")
        started = time.monotonic()
        try:
            if options["file"]:
                path = Path(options["file"])
                data, name = path.read_bytes(), path.name
                uploaded = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            else:
                dump = shadow.newest_dump()
                data, name, uploaded = dump.data, dump.key, dump.uploaded
            xml = shadow.decrypt(data)
        except (OSError, shadow.ShadowError) as error:
            raise CommandError(str(error)) from error
        age = datetime.now(UTC) - uploaded
        self.stdout.write(f"Dump {name}: uploaded {uploaded:%Y-%m-%d %H:%M} UTC, {len(xml) / 1e6:.1f} MB")
        if age > STALE_AFTER:
            self.stderr.write(f"⚠️ The newest dump is {age.days} day(s) {age.seconds // 3600} hour(s) old.")

        with tempfile.NamedTemporaryFile(suffix=".xml") as file:
            file.write(xml)
            file.flush()
            del xml
            with transaction.atomic():
                # The shadow's own records of the devices' requests survive the refresh (08 §8.3, layer 4).
                kept = _keep_mirrored_requests()
                if connection.vendor == "postgresql":
                    # PostgreSQL won't empty a table while foreign key checks are still waiting in this transaction
                    # ("pending trigger events"): run them now, then defer them again for the import.
                    with connection.cursor() as cursor:
                        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
                call_command("flush", interactive=False, verbosity=0)
                photos = {"photos_from": settings.SHADOW_PHOTOS_FROM} if settings.SHADOW_PHOTOS_FROM else {}
                # As at cutover (decided 2026-12-03): legacy key holders keep access with an assumed induction.
                call_command(
                    "import_legacy",
                    dump=file.name,
                    mark_inducted=True,
                    stdout=self.stdout,
                    stderr=self.stderr,
                    **photos,
                )
                _restore(kept)
        self.stdout.write(self.style.SUCCESS(f"Shadow site refreshed ({time.monotonic() - started:.0f} s)."))


def _keep_mirrored_requests():
    """The shadow's records of device requests from the last KEEP_DAYS days, to put back after the import."""
    from apps.shadow.models import KEEP_DAYS, MirroredRequest

    since = timezone.now() - timedelta(days=KEEP_DAYS)
    return list(MirroredRequest.objects.filter(received_at__gte=since).order_by("received_at"))


def _restore(rows):
    from apps.shadow.models import MirroredRequest

    for row in rows:
        row.pk = None  # new ids: the refresh started the id sequences again
    MirroredRequest.objects.bulk_create(rows, batch_size=1000)

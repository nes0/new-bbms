"""
The shadow site's nightly job (spec 08 §8.3): replace this site's data with the newest copy of the live legacy data,
and compare the two systems.

    python manage.py refresh_shadow                 # the newest dump from the bucket
    python manage.py refresh_shadow --file F.p7m    # a dump on disk (encrypted, as uploaded)

Runs only on the shadow site (SHADOW_SITE=True). Everything is replaced in one transaction: if the import fails,
yesterday's copy stays. Proofs of identity aren't in legacy, so none are ever copied. With SHADOW_PHOTOS_FROM
set, members' and equipment photos and expense receipts are copied too (only new or changed files are uploaded).

The shadow's own records (its answers to the devices' requests, what its dry-run billing would have done, and the
reports) are kept through the refresh. Once the new copy is in, they're compared with what legacy actually did, and
the day's comparison report is saved (apps/shadow/compare.py).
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
from apps.legacy.importer import Importer
from apps.legacy.photos import PhotoSource
from apps.legacy.source import XmlDumpSource
from apps.shadow import compare, report_email
from apps.shadow.models import KEEP_DAYS, ComparisonReport, MirroredRequest, ShadowJobRun

STALE_AFTER = timedelta(hours=30)  # a dump older than this means last night's upload didn't happen


class Command(BaseCommand):
    help = "Shadow site only: replace all data with the newest copy of the live legacy database, and compare."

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
                now = timezone.now()
                # Kept through the refresh: the shadow's own records, and the members as they were in yesterday's copy
                # (to see what legacy changed since). The shadow's own jobs have changed its data overnight, so that's
                # the snapshot kept with yesterday's report, if there is one.
                kept = _keep()
                reports = [row for row in kept if isinstance(row, ComparisonReport)]
                latest = max(reports, key=lambda r: r.made_at, default=None)
                if latest is not None and latest.baseline:
                    before = compare.snapshot_from_json(latest.baseline)
                else:
                    before = compare.member_snapshot()
                since = max((r.covers_to for r in reports), default=uploaded - timedelta(days=1))
                if connection.vendor == "postgresql":
                    # PostgreSQL won't empty a table while foreign key checks are still waiting in this transaction
                    # ("pending trigger events"): run them now, then defer them again for the import.
                    with connection.cursor() as cursor:
                        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
                call_command("flush", interactive=False, verbosity=0)
                importer = self.import_dump(file.name)
                _restore(kept)
                report = self.compare(importer, since=since, until=uploaded, now=now, before=before, dump=name)
        self.stdout.write(self.style.SUCCESS(f"Shadow site refreshed ({time.monotonic() - started:.0f} s)."))
        # After the refresh is saved: an email that fails mustn't undo it.
        if report_email.send(report):
            self.stdout.write("Comparison report emailed.")

    def import_dump(self, path):
        """The import, as `import_legacy --dump --mark-inducted [--photos-from]`: as at cutover (decided 2026-12-03),
        legacy key holders keep access with an assumed induction."""
        photos = PhotoSource(settings.SHADOW_PHOTOS_FROM) if settings.SHADOW_PHOTOS_FROM else None
        started = time.monotonic()
        importer = Importer(XmlDumpSource(path), mark_inducted=True, photos=photos)
        for line in importer.run().lines():
            self.stdout.write(line)
        self.stdout.write(f"Imported ({time.monotonic() - started:.1f} s).")
        return importer

    def compare(self, importer, *, since, until, now, before, dump):
        """The daily comparison with the live site (08 §8.3), kept as a ComparisonReport."""
        sections, total = compare.build(
            since=since,
            until=until,
            before=before,
            mirrored=list(MirroredRequest.objects.filter(received_at__gte=since - compare.MATCH_WITHIN)),
            runs=list(ShadowJobRun.objects.filter(ran_at__gte=since, ran_at__lte=now)),
            credit_differences=importer.credit_differences,
            members_counted=len(importer.members),
        )
        report = ComparisonReport.objects.create(
            made_at=now,
            covers_from=since,
            covers_to=until,
            dump=dump,
            differences=total,
            sections=sections,
            baseline=compare.snapshot_to_json(compare.member_snapshot()),
        )
        ComparisonReport.objects.exclude(pk=report.pk).exclude(baseline={}).update(baseline={})
        self.stdout.write(f"Comparison with the live site: {total} difference(s).")
        for section in sections:
            self.stdout.write(f"  {section['title']}: {section['matched']} matched, {section['differences']} differ")
        return report


def _keep():
    """The shadow's own records to put back after the import: device requests and dry-run billing from the last
    KEEP_DAYS days, and every report."""
    since = timezone.now() - timedelta(days=KEEP_DAYS)
    return [
        *MirroredRequest.objects.filter(received_at__gte=since).order_by("received_at"),
        *ShadowJobRun.objects.filter(ran_at__gte=since).order_by("ran_at"),
        *ComparisonReport.objects.order_by("made_at"),
    ]


def _restore(rows):
    """Put them back, with new ids (the refresh started the id sequences again)."""
    by_model = {}
    for row in rows:
        row.pk = None
        by_model.setdefault(type(row), []).append(row)
    for model, objects in by_model.items():
        model.objects.bulk_create(objects, batch_size=1000)

"""The shadow site's nightly refresh from an encrypted dump of the live data (spec 08 §8.3)."""

import gzip
import io
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID
from django.contrib.auth.models import Group
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from apps.legacy.importer import Importer
from apps.legacy.source import ListSource
from apps.members.models import Member


def key_and_certificate():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "bbms-shadow-test")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    return key_pem, certificate


class Recorder(ListSource):
    """Notes every table the importer reads."""

    def __init__(self):
        super().__init__({})
        self.read = set()

    def rows(self, table, order_by="id"):
        self.read.add(table)
        return super().rows(table, order_by)


def legacy_dump(roles=("trustees",), leave_out=()):
    """A `mysqldump --xml` of a legacy database with no members: every table the importer reads, plus some roles."""
    recorder = Recorder()
    Importer(recorder).run()
    parts = [
        '<?xml version="1.0"?>\n<mysqldump xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><database name="bbms">'
    ]
    for table in sorted(recorder.read - set(leave_out)):
        columns = ["id", "name"] if table == "roles" else ["id"]
        fields = "".join(f'<field Field="{c}" Type="{"int(10)" if c == "id" else "varchar(255)"}" />' for c in columns)
        parts.append(f'<table_structure name="{table}">{fields}</table_structure><table_data name="{table}">')
        if table == "roles":
            for n, role in enumerate(roles, 1):
                parts.append(f'<row><field name="id">{n}</field><field name="name">{escape(role)}</field></row>')
        parts.append("</table_data>")
    parts.append("</database></mysqldump>")
    return "".join(parts).encode()


KEY, CERT = key_and_certificate()
CERT_PEM = CERT.public_bytes(serialization.Encoding.PEM).decode()


def encrypted(xml: bytes, certificate=CERT) -> bytes:
    """What the live server uploads: the dump gzipped, then enveloped to the shadow site's certificate."""
    return (
        pkcs7.PKCS7EnvelopeBuilder()
        .set_data(gzip.compress(xml))
        .add_recipient(certificate)
        .encrypt(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary])
    )


def write(data: bytes) -> str:
    path = Path(tempfile.mkdtemp()) / "bbms-20261203T013000Z.xml.gz.p7m"
    path.write_bytes(data)
    return str(path)


@override_settings(SHADOW_SITE=True, SHADOW_DUMP_CERT=CERT_PEM, SHADOW_DUMP_PRIVATE_KEY=KEY)
class RefreshShadowTests(TestCase):
    def setUp(self):
        Member.objects.create_user("yesterday@example.com", "a-good-password", given_name="Y", family_name="Day")

    def refresh(self, path):
        out = io.StringIO()
        call_command("refresh_shadow", file=path, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def test_replaces_everything_with_the_dump(self):
        output = self.refresh(write(encrypted(legacy_dump(roles=("trustees", "admin")))))
        self.assertIn("Shadow site refreshed", output)
        self.assertFalse(Member.objects.filter(email="yesterday@example.com").exists())
        self.assertTrue(Group.objects.filter(name="trustees").exists())

    def test_the_shadows_records_of_device_requests_survive_the_refresh(self):
        from apps.shadow.models import MirroredRequest

        now = datetime.now(UTC)
        for days, path in ((1, "/acs/activity"), (100, "/acs/old")):
            MirroredRequest.objects.create(
                received_at=now - timedelta(days=days), method="POST", path=path, status=200, mirrored=True
            )
        self.refresh(write(encrypted(legacy_dump())))
        self.assertEqual(list(MirroredRequest.objects.values_list("path", flat=True)), ["/acs/activity"])  # 90 days

    def test_each_refresh_makes_a_comparison_report_and_keeps_the_shadows_notes(self):
        from apps.shadow.models import ComparisonReport, ShadowJobRun

        ShadowJobRun.objects.create(
            job="bill_members", run_for=datetime.now(UTC).date(), ran_at=datetime.now(UTC), effects={}
        )
        output = self.refresh(write(encrypted(legacy_dump())))
        self.assertIn("Comparison with the live site: 0 difference(s).", output)
        first = ComparisonReport.objects.get()
        self.assertEqual(len(first.sections), 6)
        self.assertEqual(ShadowJobRun.objects.count(), 1)
        self.refresh(write(encrypted(legacy_dump())))
        latest = ComparisonReport.objects.order_by("-made_at").first()
        self.assertEqual(ComparisonReport.objects.count(), 2)
        self.assertEqual(latest.covers_from, first.covers_to)  # each report starts where the last one ended

    def test_yesterdays_copy_as_it_was_is_the_baseline_not_the_shadows_own_changes(self):
        from unittest import mock

        from apps.shadow import compare
        from apps.shadow.models import ComparisonReport

        then = datetime.now(UTC) - timedelta(days=1)
        old = ComparisonReport.objects.create(made_at=then - timedelta(days=1), covers_to=then - timedelta(days=1))
        ComparisonReport.objects.create(
            made_at=then,
            covers_to=then,
            baseline={"4400": {"status": "active", "subscription_expires": "2027-01-05", "payment_method": "balance"}},
        )
        with mock.patch.object(compare, "build", wraps=compare.build) as build:
            self.refresh(write(encrypted(legacy_dump())))
        self.assertEqual(
            build.call_args.kwargs["before"],
            {4400: {"status": "active", "subscription_expires": "2027-01-05", "payment_method": "balance"}},
        )
        newest = ComparisonReport.objects.order_by("-made_at").first()
        self.assertEqual(newest.baseline, {})  # this dump has no members
        self.assertFalse(ComparisonReport.objects.exclude(pk=newest.pk).exclude(baseline={}).exists())  # newest only
        self.assertTrue(ComparisonReport.objects.filter(made_at=old.made_at).exists())

    @override_settings(
        SHADOW_REPORT_TO=["build-team@example.com"],
        SHADOW_REPORT_EMAIL_HOST="smtp.example.com",
        SHADOW_REPORT_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    )
    def test_the_report_is_emailed_after_the_refresh(self):
        from django.core import mail

        output = self.refresh(write(encrypted(legacy_dump())))
        self.assertIn("Comparison report emailed.", output)
        self.assertEqual([m.to for m in mail.outbox], [["build-team@example.com"]])

    def test_a_failed_import_keeps_yesterdays_copy(self):
        with self.assertRaises(KeyError):
            self.refresh(write(encrypted(legacy_dump(leave_out=["users"]))))
        self.assertTrue(Member.objects.filter(email="yesterday@example.com").exists())

    def test_a_dump_for_another_certificate_or_not_a_dump_is_refused(self):
        _other_key, other_certificate = key_and_certificate()
        with self.assertRaisesMessage(CommandError, "Couldn't decrypt the dump"):
            self.refresh(write(encrypted(legacy_dump(), certificate=other_certificate)))
        with self.assertRaisesMessage(CommandError, "Couldn't decrypt the dump"):
            self.refresh(write(b"not a dump"))
        self.assertTrue(Member.objects.filter(email="yesterday@example.com").exists())

    @override_settings(SHADOW_DUMP_PRIVATE_KEY="")
    def test_needs_its_key(self):
        with self.assertRaisesMessage(CommandError, "SHADOW_DUMP_PRIVATE_KEY must both be set"):
            self.refresh(write(b"x"))

    @override_settings(SHADOW_SITE=False)
    def test_never_runs_anywhere_but_the_shadow_site(self):
        with self.assertRaisesMessage(CommandError, "only runs on the shadow site"):
            self.refresh(write(encrypted(legacy_dump())))
        self.assertTrue(Member.objects.filter(email="yesterday@example.com").exists())

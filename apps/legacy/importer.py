"""
Copy the legacy system's data into the new models (spec 08 §8.2).

Run through `manage.py import_legacy`, always into an **empty** database: the script is meant to be run again and
again against fresh copies of production before the real cutover, so it never tries to merge into existing data.

What is imported so far (the apps that exist): members (with how they pay, what they've paid up to and who confirmed
their general induction), their addresses, photos (with --photos-from), audit log and roles, subscription charges,
the payments ledger (linked to charges, sessions and inductions, with credit checked against legacy), key fobs,
devices (keeping their API keys, so today's door and laser keep working), equipment (and its photos, with
--photos-from), inductions, machine usage sessions and the door log.
Everything else is counted and listed as "not imported yet".

The report only ever shows legacy **ids** and counts, never names or email addresses, so it's safe to share.
"""

import hashlib
import io
import json
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, Permission
from django.core.files.base import ContentFile
from django.utils import timezone
from django.utils.text import slugify

from apps.access import tags
from apps.access.models import AccessEvent, Device, KeyFob
from apps.billing.membership import DIRECT_DEBIT_ARRIVAL_DAYS, add_month
from apps.billing.models import Charge
from apps.equipment import photos as equipment_photos
from apps.equipment import rules
from apps.equipment.models import Equipment, EquipmentPhoto, Induction, UsageSession
from apps.members.hashers import from_legacy_hash
from apps.members.models import Address, Member, MemberChange, MemberPhoto
from apps.notifications.models import Notification
from apps.payments.credit import credit_by_member
from apps.payments.models import Payment

BATCH = 2000

# Legacy statuses that don't exist any more (03). ❓ Provisional: confirm with the trustees.
STATUS_MAP = {
    "setting-up": Member.Status.SETTING_UP,
    "active": Member.Status.ACTIVE,
    "suspended": Member.Status.SUSPENDED,
    "leaving": Member.Status.LEAVING,
    "left": Member.Status.LEFT,
    "honorary": Member.Status.HONORARY,
    "payment-warning": Member.Status.ACTIVE,  # legacy only, and it still let members in (05 §5.2)
    "on-hold": Member.Status.SUSPENDED,  # display only in legacy, with no access
}

# The "Member Box" equipment item becomes a "box paid" flag instead (08 §8.2, decided 2026-11-07).
BOX_INDUCTION_KEY = "box"

# How members pay (02 §2.2). Old-style GoCardless subscriptions are dropped: those members must be moved to a
# Direct Debit before cutover (08), so they're imported with no method and listed.
PAYMENT_METHOD_MAP = {
    "": Member.PaymentMethod.NONE,
    "gocardless-variable": Member.PaymentMethod.DIRECT_DEBIT,
    "balance": Member.PaymentMethod.CREDIT,
    "standing-order": Member.PaymentMethod.STANDING_ORDER,
    "paypal": Member.PaymentMethod.PAYPAL,
    "cash": Member.PaymentMethod.CASH,
}

CHARGE_STATUSES = {status.value for status in Charge.Status}

SESSION_REASONS = {
    "": UsageSession.Reason.NORMAL,
    "training": UsageSession.Reason.TRAINING,
    "testing": UsageSession.Reason.TESTING,
}

NOT_IMPORTED_YET = []


def store_once(field, data: bytes, folder: str, suffix: str):
    """
    Point a file field at `data`, stored under a name made from its contents (`<folder>/<sha256><suffix>`), uploading
    it only if that file isn't there already. Importing the same photo again (the shadow site's nightly refresh, 08
    §8.3) stores nothing new. The name says nothing about whose file it is, and can't be guessed without the file.
    """
    name = f"{folder}/{hashlib.sha256(data).hexdigest()}{suffix}"
    if not field.storage.exists(name):
        name = field.storage.save(name, ContentFile(data))
    field.name = name


NOT_IMPORTED_YET = []
NEVER_IMPORTED = ["storage_boxes", "detected_devices", "settings", "failed_jobs", "password_reminders", "migrations"]


# Payments (02 §2.4, 04 §4.1). Any other legacy reason is a consumable service (e.g. a printer), kept in the reference.
PAYMENT_REASONS = {
    "subscription": Payment.Reason.SUBSCRIPTION,
    "induction": Payment.Reason.INDUCTION,
    "door-key": Payment.Reason.KEY_DEPOSIT,
    "key-deposit": Payment.Reason.KEY_DEPOSIT,
    "storage-box": Payment.Reason.STORAGE_BOX,
    "balance": Payment.Reason.BALANCE,
    "equipment-fee": Payment.Reason.EQUIPMENT_FEE,
    "withdrawal": Payment.Reason.WITHDRAWAL,
    "donation": Payment.Reason.DONATION,
    "costs": Payment.Reason.COSTS,
    "transfer": Payment.Reason.TRANSFER,
}
PAYMENT_SOURCES = {source.value: source for source in Payment.Source}
# Legacy stored GoCardless's own statuses as they came. Credit counts paid, pending and withdrawn (04 §4.7).
PAYMENT_STATUSES = {
    "paid": Payment.Status.PAID,
    "confirmed": Payment.Status.PAID,
    "paid_out": Payment.Status.PAID,
    "pending": Payment.Status.PENDING,
    "pending_submission": Payment.Status.PENDING,
    "pending_customer_approval": Payment.Status.PENDING,
    "submitted": Payment.Status.PENDING,
    "withdrawn": Payment.Status.WITHDRAWN,
    "failed": Payment.Status.FAILED,
    "charged_back": Payment.Status.FAILED,
    "customer_approval_denied": Payment.Status.FAILED,
    "late_failure_settled": Payment.Status.FAILED,
    "cancelled": Payment.Status.CANCELLED,
    "refunded": Payment.Status.CANCELLED,
}


# ---- Turning legacy values into Python values -------------------------------------------------------------------


def when(value):
    """A legacy timestamp (stored in UTC) as an aware datetime, or None for empty and zero dates."""
    if value in (None, ""):
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None  # '0000-00-00 00:00:00'
    if isinstance(value, datetime):
        return value if timezone.is_aware(value) else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    return None


def day(value):
    moment = when(value)
    return moment.date() if moment else None


def text(value, limit=None):
    result = ("" if value is None else str(value)).strip()
    return result[:limit] if limit else result


def flag(value):
    return bool(value) and value not in ("0", 0)


def pence(pounds):
    """Legacy money (pounds, as a MySQL double) in pence, rounding half up (08 §8.2)."""
    return int((Decimal(str(pounds or 0)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# ---- The report ---------------------------------------------------------------------------------------------------


class Report:
    SAMPLE_IDS = 10

    def __init__(self):
        self.read = Counter()
        self.imported = Counter()
        self.skipped = defaultdict(lambda: defaultdict(list))  # table -> reason -> [legacy ids]
        self.notes = []

    def skip(self, table, reason, legacy_id):
        self.skipped[table][reason].append(legacy_id)

    def note(self, message):
        self.notes.append(message)

    def lines(self):
        yield "Imported:"
        for table in self.read:
            skipped = sum(len(ids) for ids in self.skipped[table].values())
            yield f"  {table}: {self.read[table]} read, {self.imported[table]} imported, {skipped} skipped"
            for reason, ids in self.skipped[table].items():
                sample = ", ".join(str(i) for i in ids[: self.SAMPLE_IDS])
                more = f" and {len(ids) - self.SAMPLE_IDS} more" if len(ids) > self.SAMPLE_IDS else ""
                yield f"    - {reason}: {len(ids)} (legacy ids {sample}{more})"
        if self.notes:
            yield "Notes:"
            for message in self.notes:
                yield f"  - {message}"


# ---- The importer -------------------------------------------------------------------------------------------------


class Importer:
    """`mark_inducted`: give every imported key holder whose general induction legacy didn't confirm an assumed one,
    so they keep 24-hour access (decided 2026-12-03, 05 §5.9). `photos`: a photos.PhotoSource
    to copy members' photos from; without it, photos aren't copied.
    """

    def __init__(self, source, now=None, *, mark_inducted=False, photos=None):
        self.source = source
        self.mark_inducted = mark_inducted
        self.photos = photos
        self.report = Report()
        self.now = now or timezone.now()
        self.members = {}  # legacy user id -> Member
        self.groups = {}  # legacy role id -> Group
        self.fobs = {}  # legacy key fob id -> KeyFob
        self.devices = {}  # device id (e.g. "main-door") -> Device
        self.equipment = {}  # slug -> Equipment
        self.box_paid_user_ids = []  # legacy user ids who'll get the "box paid" flag
        self.box_payments = {}  # legacy user id -> legacy id of the payment that paid their box
        self.inducted_by = {}  # legacy user id -> legacy id of who confirmed their general induction
        self.legacy_credit = {}  # legacy user id -> their cached credit in legacy (users.cash_balance, pence)
        self.credit_differences = []  # (legacy user id, new minus legacy in pence), for the shadow's comparison
        self.user_hashes = {}  # legacy user id -> users.hash (names their photos)
        self.induction_payments = {}  # legacy induction id -> legacy payment id
        self.match_strings = {}  # legacy user id -> users.import_match_string, tidied

    def run(self):
        # List every table in the report, even empty ones, in the order they're imported.
        for table in (
            "users",
            "audit_log",
            "notifications",
            "user_address",
            "subscription_charge",
            "profile_data",
            "roles",
            "role_user",
            "key_fobs",
            "equipment",
            "acs_nodes",
            "inductions",
            "equipment_log",
            "payments",
            "access_log",
            "proposals",
            "proposal_votes",
            "expenses",
        ):
            self.report.read[table] += 0
        self.import_members()
        self.import_audit_log()
        self.import_notifications()
        self.import_addresses()
        self.import_charges()
        self.import_profiles()
        self.import_roles()
        self.import_fobs()
        self.import_equipment()
        self.import_devices()
        self.import_inductions()
        self.import_sessions()
        self.import_payments()
        self.import_access_log()
        self.import_proposals()
        self.import_expenses()
        self.list_not_imported()
        return self.report

    # -- Members ----------------------------------------------------------------------------------------------------

    def import_members(self):
        table, report = "users", self.report
        unusable_password = make_password(None)
        seen_emails = {}
        statuses = Counter()
        dropped_methods = defaultdict(list)
        batch = []
        for row in self.source.rows(table):
            report.read[table] += 1
            email = text(row.get("email")).lower()
            if not email:
                report.skip(table, "no email address", row["id"])
                continue
            if email in seen_emails:
                report.skip(table, f"same email as legacy user {seen_emails[email]}", row["id"])
                continue
            seen_emails[email] = row["id"]
            legacy_status = text(row.get("status"))
            status = STATUS_MAP.get(legacy_status)
            if status is None:
                status = Member.Status.SUSPENDED
                report.note(f"user {row['id']}: unknown status {legacy_status!r}, imported as suspended")
            statuses[legacy_status] += 1
            password = text(row.get("password"))
            legacy_method = text(row.get("payment_method"))
            method = PAYMENT_METHOD_MAP.get(legacy_method)
            if method is None:
                dropped_methods[legacy_method].append(row["id"])
                method = Member.PaymentMethod.NONE
            payment_day = int(row.get("payment_day") or 0) or None
            if payment_day is not None and payment_day > 28:
                payment_day = 1  # as legacy did (02 §2.2)
            pounds = int(row.get("monthly_subscription") or 0)
            if row.get("inducted_by"):
                self.inducted_by[row["id"]] = row["inducted_by"]
            self.legacy_credit[row["id"]] = int(row.get("cash_balance") or 0)
            if text(row.get("hash")):
                self.user_hashes[row["id"]] = text(row.get("hash"))
            match_text = " ".join(text(row.get("import_match_string")).upper().split())
            if match_text:
                self.match_strings[row["id"]] = match_text  # how its statement import knew their bank payments
            paypal_email = text(row.get("secondary_email"), 254).lower()  # legacy matched PayPal payments by it
            if paypal_email == email:
                paypal_email = ""
            batch.append(
                Member(
                    email=email,
                    password=from_legacy_hash(password) if password.startswith("$2") else unusable_password,
                    given_name=text(row.get("given_name"), 100),
                    family_name=text(row.get("family_name"), 100),
                    phone=text(row.get("phone"), 30),
                    emergency_contact=text(row.get("emergency_contact"), 255),
                    status=status,
                    trusted=flag(row.get("trusted")),
                    key_holder=flag(row.get("key_holder")),
                    founder=flag(row.get("founder")),
                    induction_completed=flag(row.get("induction_completed")),
                    rules_agreed_at=when(row.get("rules_agreed")),
                    email_verified_at=self.now,  # assumed confirmed by hand in the past (03 §3.1)
                    profile_private=flag(row.get("profile_private")),
                    banned=flag(row.get("banned")),
                    banned_at=when(row.get("banned_date")),
                    banned_reason=text(row.get("banned_reason")),
                    notes=text(row.get("notes")),
                    payment_method=method,
                    payment_day=payment_day,
                    monthly_subscription_pence=pounds * 100 if pounds > 0 else None,
                    mandate_id=text(row.get("mandate_id"), 50),
                    paypal_email=paypal_email,
                    subscription_expires=day(row.get("subscription_expires")),
                    legacy_id=row["id"],
                    date_joined=when(row.get("created_at")) or self.now,
                )
            )
        Member.objects.bulk_create(batch, batch_size=500)
        report.imported[table] = len(batch)
        self.members = {m.legacy_id: m for m in Member.objects.filter(legacy_id__isnull=False)}
        self.link_inductions_confirmed()
        self.import_bank_matches()
        report.note("legacy statuses: " + ", ".join(f"{s or '(blank)'} {n}" for s, n in sorted(statuses.items())))
        for old in ("payment-warning", "on-hold"):
            if statuses[old]:
                report.note(f"{statuses[old]} '{old}' members imported as {STATUS_MAP[old].label.lower()} (❓)")
        for old, ids in sorted(dropped_methods.items()):
            sample = ", ".join(str(i) for i in ids[:10])
            report.note(
                f"{len(ids)} member(s) paying by '{old}', which isn't supported any more, imported with no payment "
                f"method: move them to Direct Debit before cutover (legacy ids {sample})"
            )

    def import_bank_matches(self):
        """Legacy's "import match string": text in a member's bank payments (04 §4.6). A string shared by two
        members can't tell them apart, so it isn't kept; finance confirms those payments by hand."""
        from apps.finance.models import BankMatch

        owners = defaultdict(list)
        for legacy_id, match_text in self.match_strings.items():
            if legacy_id in self.members and len(match_text) >= 3:
                owners[match_text].append(self.members[legacy_id])
        shared = sorted(t for t, members in owners.items() if len(members) > 1)
        BankMatch.objects.bulk_create(
            [BankMatch(text=t, whole=False, member=members[0]) for t, members in owners.items() if len(members) == 1],
            ignore_conflicts=True,
        )
        self.report.note(f"{len(owners) - len(shared)} bank statement match strings imported")
        if shared:
            self.report.note(f"{len(shared)} match string(s) used by more than one member weren't imported")

    def import_charges(self):
        """Subscription charges, as they are (08 §8.2). The payments they link to come with the payments import."""
        table, report = "subscription_charge", self.report
        batch, seen = [], set()
        for row in self.source.rows(table):
            report.read[table] += 1
            member = self.members.get(row.get("user_id"))
            if member is None:
                report.skip(table, "no such member", row["id"])
                continue
            charge_date = day(row.get("charge_date"))
            if charge_date is None:
                report.skip(table, "no charge date", row["id"])
                continue
            if (member.pk, charge_date) in seen:
                report.skip(table, "a second charge for the same member and date", row["id"])
                continue
            seen.add((member.pk, charge_date))
            status = text(row.get("status"))
            if status not in CHARGE_STATUSES:
                report.skip(table, f"unknown status {status!r}", row["id"])
                continue
            amount = pence(row.get("amount"))  # legacy keeps charge amounts in whole pounds
            batch.append(
                Charge(
                    member=member,
                    kind=Charge.Kind.SUBSCRIPTION,
                    charge_date=charge_date,
                    amount_pence=amount if amount > 0 else None,
                    status=status,
                    paid_on=day(row.get("payment_date")) if status == Charge.Status.PAID else None,
                    created_at=when(row.get("created_at")) or self.now,
                    legacy_id=row["id"],
                )
            )
        Charge.objects.bulk_create(batch, batch_size=BATCH)
        report.imported[table] = len(batch)

    def import_profiles(self):
        """Photo flags onto the member; links, tagline, description and skills into their profile (06 §6.1).

        Every member gets a profile, with or without a legacy row. Google+ links aren't kept (it closed in 2019).
        """
        from apps.profiles import skills
        from apps.profiles.forms import PREFIXES, USERNAME
        from apps.profiles.models import Profile

        table, report = "profile_data", self.report
        changed, pending_photos, pending_ids, profiles = [], 0, [], {}
        dropped_links, unknown_skills = 0, Counter()

        def username(value):
            nonlocal dropped_links
            value = PREFIXES.sub("", text(value)).strip("/")
            if value and not USERNAME.match(value):
                dropped_links += 1
                return ""
            return value[:50]

        for row in self.source.rows(table):
            report.read[table] += 1
            member = self.members.get(row.get("user_id"))
            if member is None:
                report.skip(table, "no such member", row["id"])
                continue
            member.photo_approved = flag(row.get("profile_photo"))
            member.photo_on_wall = flag(row.get("profile_photo_on_wall"))
            if flag(row.get("new_profile_photo")):
                pending_photos += 1
                pending_ids.append(member.legacy_id)
            changed.append(member)
            try:
                keys = json.loads(text(row.get("skills_array")) or "[]")
            except ValueError:
                keys = []
            keys = [
                str(k) for k in (keys.values() if isinstance(keys, dict) else keys if isinstance(keys, list) else [])
            ]
            unknown_skills.update(k for k in keys if k not in skills.BY_KEY)
            website = text(row.get("website"), 200)
            if website and not website.lower().startswith(("http://", "https://")):
                website = f"https://{website}"
            profiles[member.pk] = Profile(
                member=member,
                tagline=text(row.get("tagline"), 250),
                description=text(row.get("description"), 5000),
                skills=[k for k in keys if k in skills.BY_KEY],
                website=website,
                github=username(row.get("github")),
                twitter=username(row.get("twitter")),
                facebook=username(row.get("facebook")),
                irc=text(row.get("irc"), 50),
                photo_private=flag(row.get("profile_photo_private")),
            )
        Member.objects.bulk_update(changed, ["photo_approved", "photo_on_wall"], batch_size=500)
        for member in self.members.values():
            profiles.setdefault(member.pk, Profile(member=member))
        Profile.objects.bulk_create(profiles.values(), batch_size=500)
        report.imported[table] = len(changed)
        report.note(f"{len(profiles)} profiles made; {pending_photos} new photos awaited approval")
        if dropped_links:
            report.note(f"{dropped_links} social link(s) that weren't usernames were left out")
        if unknown_skills:
            report.note(
                "skills not on the list, left out: " + ", ".join(f"{k} ({n})" for k, n in unknown_skills.items())
            )
        self.import_photos(changed, pending=set(pending_ids))

    def import_photos(self, members, pending):
        """Copy members' photos from legacy's S3 bucket to private storage (08 §8.2), if a photo source was given."""
        wanted = [(m, MemberPhoto.Kind.CURRENT) for m in members if m.photo_approved]
        wanted += [(m, MemberPhoto.Kind.PENDING) for m in members if m.legacy_id in pending]
        if self.photos is None:
            if wanted:
                self.report.note(f"photos not copied ({len(wanted)} to copy): run with --photos-from to copy them")
            return
        copied, missing = Counter(), []
        for member, kind in wanted:
            user_hash = self.user_hashes.get(member.legacy_id)
            found = self.photos.fetch(user_hash, kind) if user_hash else None
            if found is None:
                missing.append(member.legacy_id)
                continue
            copied[kind] += 1
            if self.photos.save:
                photo = MemberPhoto(member=member, kind=kind, uploaded_at=self.now)
                store_once(photo.image, found[0], "member-photos", ".png")
                store_once(photo.thumbnail, found[1], "member-photos", ".png")
                photo.save()
        verb = "copied" if self.photos.save else "found (dry run: not copied)"
        self.report.note(
            f"photos {verb}: {copied[MemberPhoto.Kind.CURRENT]} approved, {copied[MemberPhoto.Kind.PENDING]} waiting "
            "for approval"
        )
        if missing:
            sample = ", ".join(str(i) for i in sorted(missing)[:10])
            self.report.note(f"{len(missing)} photo(s) couldn't be fetched (legacy user ids {sample})")

    def link_inductions_confirmed(self):
        """Who confirmed each member's general induction (05 §5.9). Legacy didn't record when."""
        unknown = []
        for legacy_id, confirmer_id in self.inducted_by.items():
            member, confirmer = self.members.get(legacy_id), self.members.get(confirmer_id)
            if member is None:
                continue
            if confirmer is None:
                unknown.append(legacy_id)
                continue
            Member.objects.filter(pk=member.pk).update(inducted_by=confirmer)
        if unknown:
            self.report.note(
                f"{len(unknown)} general induction(s) confirmed by someone not imported: "
                "listed as waiting to be confirmed (legacy ids " + ", ".join(str(i) for i in unknown[:10]) + ")"
            )
        if self.mark_inducted:
            self.mark_members_inducted()
        # The door now needs a confirmed general induction (05 §5.2), which legacy didn't check.
        unconfirmed = (
            Member.objects.filter(key_holder=True, inducted_by__isnull=True, inducted_at__isnull=True)
            .exclude(status=Member.Status.LEFT)
            .order_by("legacy_id")
            .values_list("legacy_id", flat=True)
        )
        if unconfirmed:
            sample = ", ".join(str(i) for i in unconfirmed[:10])
            self.report.note(
                f"⚠️ {len(unconfirmed)} key holder(s) without a confirmed general induction: the door won't open for "
                f"them until it's confirmed (legacy ids {sample})"
            )

    def mark_members_inducted(self):
        """--mark-inducted: key holders whose induction legacy didn't confirm get an assumed one, confirmed at the
        import (05 §5.9). Once the general induction course exists they must complete it within a grace period."""
        members = Member.objects.filter(
            legacy_id__isnull=False, key_holder=True, inducted_by__isnull=True, inducted_at__isnull=True
        )
        ids = list(members.values_list("pk", flat=True))
        Member.objects.filter(pk__in=ids).update(induction_completed=True, inducted_at=self.now, induction_assumed=True)
        MemberChange.objects.bulk_create(
            [
                MemberChange(
                    member_id=pk,
                    field="induction confirmed by",
                    new_value="the legacy import (--mark-inducted)",
                    changed_at=self.now,
                )
                for pk in ids
            ],
            batch_size=BATCH,
        )
        self.report.note(f"--mark-inducted: {len(ids)} key holder(s) given an assumed general induction (05 §5.9)")

    def import_addresses(self):
        """Members' addresses (02 §2.3): the latest approved one, and a later change still waiting for approval."""
        table, report = "user_address", self.report
        by_member = defaultdict(list)
        for row in self.source.rows(table):
            report.read[table] += 1
            if row.get("user_id") not in self.members:
                report.skip(table, "no such member", row["id"])
                continue
            if not text(row.get("line_1")):
                report.skip(table, "no first line", row["id"])
                continue
            by_member[row["user_id"]].append(row)
        batch = []
        for user_id, rows in by_member.items():
            rows.sort(key=lambda r: (when(r.get("created_at")) or datetime.min.replace(tzinfo=UTC), r["id"]))
            approved = [r for r in rows if flag(r.get("approved"))]
            current = approved[-1] if approved else None
            for older in approved[:-1]:
                report.skip(table, "an older approved address (replaced)", older["id"])
            waiting = [r for r in rows if not flag(r.get("approved")) and (current is None or r["id"] > current["id"])]
            for older in waiting[:-1]:
                report.skip(table, "an older change waiting for approval (replaced)", older["id"])
            for r in rows:
                if not flag(r.get("approved")) and r not in waiting:
                    report.skip(table, "a change older than the approved address", r["id"])
            for row in [r for r in (current, waiting[-1] if waiting else None) if r]:
                batch.append(
                    Address(
                        member=self.members[user_id],
                        line_1=text(row.get("line_1"), 255),
                        line_2=text(row.get("line_2"), 255),
                        line_3=text(row.get("line_3"), 255),
                        line_4=text(row.get("line_4"), 255),
                        postcode=text(row.get("postcode"), 10).upper(),
                        approved=flag(row.get("approved")),
                        created_at=when(row.get("created_at")) or self.now,
                    )
                )
        Address.objects.bulk_create(batch, batch_size=BATCH)
        report.imported[table] = len(batch)
        waiting_count = sum(1 for a in batch if not a.approved)
        if waiting_count:
            report.note(f"{waiting_count} address change(s) waiting for approval: see Addresses in the admin")

    def import_audit_log(self):
        """The legacy audit log (02 §2.3): one row per admin change to a member's flags, as free text."""
        table, report = "audit_log", self.report
        batch = []
        for row in self.source.rows(table):
            report.read[table] += 1
            member = self.members.get(row.get("user_id"))
            if member is None:
                report.skip(table, "no such member", row["id"])
                continue
            action = text(row.get("action"))
            description = text(row.get("description"))
            batch.append(
                MemberChange(
                    member=member,
                    field="legacy",
                    new_value=(description if action in ("", "user_updated") else f"{action}: {description}")[:255],
                    changed_by=self.members.get(row.get("admin_id")),
                    changed_at=when(row.get("created_at")) or self.now,
                )
            )
        MemberChange.objects.bulk_create(batch, batch_size=500)
        report.imported[table] = len(batch)

    def import_notifications(self):
        """Members' in-app notifications (06 §6.5). Legacy's `hash` is the key that stops one being sent twice."""
        table, report = "notifications", self.report
        batch, seen = [], set()
        for row in self.source.rows(table):
            report.read[table] += 1
            member = self.members.get(row.get("user_id"))
            if member is None:
                report.skip(table, "no such member", row["id"])
                continue
            key = text(row.get("hash"), 150)
            if key and (member.pk, key) in seen:
                report.skip(table, "the same notification twice for a member", row["id"])
                continue
            seen.add((member.pk, key))
            batch.append(
                Notification(
                    member=member,
                    kind=text(row.get("type"), 100),
                    message=text(row.get("message")),
                    key=key,
                    unread=flag(row.get("unread")),
                    created_at=when(row.get("notified_at")) or when(row.get("created_at")) or self.now,
                    legacy_id=row["id"],
                )
            )
        Notification.objects.bulk_create(batch, batch_size=500)
        report.imported[table] = len(batch)

    def import_roles(self):
        report = self.report
        for row in self.source.rows("roles"):
            report.read["roles"] += 1
            group = Group.objects.get_or_create(name=text(row.get("name"), 150))[0]
            self.groups[row["id"]] = group
            self._import_role_info(group, row)
            report.imported["roles"] += 1

        admins, links = set(), set()
        for row in self.source.rows("role_user"):
            report.read["role_user"] += 1
            member, group = self.members.get(row.get("user_id")), self.groups.get(row.get("role_id"))
            if member is None or group is None:
                report.skip("role_user", "no such member or role", row["id"])
                continue
            links.add((member.pk, group.pk))
            if group.name == "admin":
                admins.add(member.pk)
        Through = Member.groups.through
        Through.objects.bulk_create([Through(member_id=m, group_id=g) for m, g in links], ignore_conflicts=True)
        Member.objects.filter(pk__in=admins).update(is_staff=True, is_superuser=True)
        # Legacy's comms role confirmed general inductions (01 §1.3, 05 §5.9).
        comms = next((g for g in self.groups.values() if g.name == "comms"), None)
        if comms is not None:
            confirm = Permission.objects.get(content_type__app_label="members", codename="confirm_general_inductions")
            comms.permissions.add(confirm)
        # Legacy's finance role saw everyone's expenses (06 §6.4); admins approve them.
        finance = next((g for g in self.groups.values() if g.name == "finance"), None)
        if finance is not None:
            finance.permissions.add(
                Permission.objects.get(content_type__app_label="expenses", codename="see_all_expenses"),
                # The payments, charges and statement import pages (01 §1.3, 04 §4.6, §4.8).
                Permission.objects.get(content_type__app_label="finance", codename="see_finance"),
                Permission.objects.get(content_type__app_label="finance", codename="manage_finance"),
            )
        # Legacy let the laser role email everyone trained on the laser (06 §6.6); now it's a rule admins can change.
        laser = next((g for g in self.groups.values() if g.name == "laser"), None)
        if laser is not None:
            from apps.group_email.models import SenderRule

            SenderRule.objects.get_or_create(
                sender=SenderRule.Sender.ROLE,
                sender_role=laser,
                audience=SenderRule.Audience.TRAINED,
                category="laser",
            )
        report.imported["role_user"] = len(links)
        report.note(f"{len(admins)} members of the 'admin' role can use the admin site (other roles: groups only)")

    def _import_role_info(self, group, row):
        """What the groups page says about a role (06 §6.1). Legacy's private role email isn't shown, so isn't kept,
        and its Slack channel names are dropped with Slack (Discord channels are added in the admin, 06 §6.14).
        """
        from apps.profiles.models import RoleInfo

        email = text(row.get("email_public"), 254)
        if email.lower().startswith("mailto:"):
            email = email[7:]
        RoleInfo.objects.update_or_create(
            group=group,
            defaults={
                "title": text(row.get("title"), 100),
                "description": text(row.get("description")),
                "email": email if "@" in email else "",
            },
        )

    # -- Fobs and devices --------------------------------------------------------------------------------------------

    def import_fobs(self):
        table, report = "key_fobs", self.report
        rows = list(self.source.rows(table))
        report.read[table] = len(rows)
        # Where two fobs clash, keep the active one, then the most recently changed.
        rows.sort(
            key=lambda r: (
                flag(r.get("active")) and not flag(r.get("lost")),
                when(r.get("updated_at")) or datetime.min.replace(tzinfo=UTC),
                r["id"],
            ),
            reverse=True,
        )
        formats = Counter()
        seen_tags, seen_cards = {}, {}
        batch = []
        for row in rows:
            member = self.members.get(row.get("user_id"))
            if member is None:
                report.skip(table, "no such member", row["id"])
                continue
            tag = tags.normalise(row.get("key_id"))
            if not tag:
                report.skip(table, "empty tag", row["id"])
                continue
            if len(tag) > 12:
                report.skip(table, "tag longer than 12 characters", row["id"])
                continue
            card = tags.card_number(tag)
            if tags.is_valid_full_tag(tag):
                formats["12 hex digits, valid checksum"] += 1
            elif tag.startswith("BB"):
                formats["'BB' + 10 (very old style)"] += 1
            else:
                formats[f"{len(tag)} characters, other"] += 1
            if tag in seen_tags:
                report.skip(table, "same tag as another fob", row["id"])
                continue
            if card is not None and card in seen_cards:
                report.skip(table, "same card number as another fob", row["id"])
                continue
            seen_tags[tag] = row["id"]
            if card is not None:
                seen_cards[card] = row["id"]
            lost = flag(row.get("lost"))
            batch.append(
                KeyFob(
                    member=member,
                    tag_id=tag,
                    card_number=card,
                    active=flag(row.get("active")) and not lost,
                    issued_at=when(row.get("created_at")) or self.now,
                    lost_at=(when(row.get("updated_at")) or self.now) if lost else None,
                    legacy_id=row["id"],
                )
            )
        KeyFob.objects.bulk_create(batch, batch_size=BATCH)
        report.imported[table] = len(batch)
        self.fobs = {f.legacy_id: f for f in KeyFob.objects.filter(legacy_id__isnull=False)}
        report.note("fob tag formats: " + ", ".join(f"{name} {n}" for name, n in formats.most_common()))

    def import_devices(self):
        table, report = "acs_nodes", self.report
        for row in self.source.rows(table):
            report.read[table] += 1
            device_id = slugify(text(row.get("device_id")))[:64]
            if not device_id or device_id in self.devices:
                report.skip(table, "missing or repeated device id", row["id"])
                continue
            if flag(row.get("entry_device")):
                role = Device.Role.ENTRY
            elif device_id == "main-door":
                role = Device.Role.ENTRY
                report.note(f"device {row['id']} (main-door) isn't marked as an entry device; imported as the door")
            else:
                role = Device.Role.EQUIPMENT
                if device_id not in self.equipment:
                    report.note(f"equipment device {row['id']} ({device_id}) matches no equipment slug")
            device = Device(
                name=text(row.get("name"), 100) or device_id,
                device_id=device_id,
                role=role,
                monitor_heartbeat=flag(row.get("monitor_heartbeat")),
                last_boot=when(row.get("last_boot")),
                last_heartbeat=when(row.get("last_heartbeat")),
                legacy_id=row["id"],
            )
            api_key = text(row.get("api_key"))
            if api_key:
                device.set_api_key(api_key)  # the same key, so the device needs no change (08 §8.2)
            else:
                device.generate_api_key()
                report.note(f"device {row['id']} ({device_id}) had no API key; it was given a new one")
            device.save()
            self.devices[device_id] = device
            report.imported[table] += 1

    # -- Equipment, inductions and sessions -------------------------------------------------------------------------

    def import_equipment(self):
        table, report = "equipment", self.report
        photo_names = {}  # slug -> legacy photo file names, in legacy's order
        for row in self.source.rows(table):
            report.read[table] += 1
            category = text(row.get("induction_category"), 64)
            if category.lower() == BOX_INDUCTION_KEY:
                report.skip(table, "the Member Box item (becomes the box-paid flag)", row["id"])
                continue
            slug = slugify(text(row.get("slug")) or text(row.get("name")))[:60] or f"equipment-{row['id']}"
            base, n = slug, 2
            while slug in self.equipment:
                slug, n = f"{base}-{n}", n + 1
            per = text(row.get("usage_cost_per")).lower()
            rate = int(row.get("usage_cost") or 0)
            if rate and per not in ("", "hour"):
                report.note(f"equipment {row['id']} charges per {per!r}, which isn't supported; usage cost set to 0")
                rate = 0
            device_key = text(row.get("device_key"))
            if device_key and device_key != slug:
                report.note(f"equipment {row['id']}: device key {device_key!r} differs from its slug {slug!r}")
            permaloan = self.members.get(row.get("permaloan_user_id")) if flag(row.get("permaloan")) else None
            self.equipment[slug] = Equipment.objects.create(
                name=text(row.get("name"), 100) or slug,
                slug=slug,
                team=self.groups.get(row.get("managing_role_id")),
                manufacturer=text(row.get("manufacturer"), 100),
                model_number=text(row.get("model_number"), 100),
                serial_number=text(row.get("serial_number"), 100),
                asset_tag_id=text(row.get("asset_tag_id"), 50),
                room=text(row.get("room"), 100),
                description=text(row.get("description")),
                help_text=text(row.get("help_text")),
                ppe=self._ppe(row.get("ppe")),
                requires_induction=flag(row.get("requires_induction")),
                induction_category=category,
                induction_fee_pence=int(row.get("access_fee") or 0) * 100,  # legacy: whole pounds
                usage_cost_pence_per_hour=rate,  # legacy: pence
                status=Equipment.Status.WORKING if flag(row.get("working")) else Equipment.Status.OUT_OF_ORDER,
                status_since=when(row.get("updated_at")) or self.now,
                permaloan_member=permaloan,
                archived=flag(row.get("archive")),
                obtained_at=day(row.get("obtained_at")),
                removed_at=day(row.get("removed_at")),
                legacy_id=row["id"],
            )
            photo_names[slug] = self._photo_names(row.get("photos"))
            report.imported[table] += 1
        self.import_equipment_photos(photo_names)

    @staticmethod
    def _photo_names(value):
        """Legacy's `equipment.photos`: a JSON list of {"path": "<random>.jpg"}."""
        try:
            items = json.loads(text(value) or "[]")
        except ValueError:
            return []
        if not isinstance(items, list):
            return []
        return [text(item.get("path")) for item in items if isinstance(item, dict) and text(item.get("path"))]

    def import_equipment_photos(self, photo_names):
        """Copy equipment photos from legacy's S3 bucket to private storage (08 §8.2), with --photos-from."""
        wanted = sum(len(names) for names in photo_names.values())
        if not wanted:
            return
        if self.photos is None:
            self.report.note(f"equipment photos not copied ({wanted} to copy): run with --photos-from to copy them")
            return
        copied, missing = 0, []
        for slug, names in photo_names.items():
            for position, name in enumerate(names):
                data = self.photos.fetch_equipment_photo(name)
                if data is None:
                    missing.append(slug)
                    continue
                try:
                    images = equipment_photos.process(io.BytesIO(data))
                except equipment_photos.BadPhoto:
                    missing.append(slug)
                    continue
                if self.photos.save:
                    photo = EquipmentPhoto(equipment=self.equipment[slug], position=position, uploaded_at=self.now)
                    store_once(photo.image, images[0], "equipment-photos", ".jpg")
                    store_once(photo.thumbnail, images[1], "equipment-photos", ".jpg")
                    photo.save()
                copied += 1
        verb = "copied" if self.photos.save else "found (dry run: not copied)"
        self.report.note(f"equipment photos {verb}: {copied} of {wanted}")
        if missing:
            sample = ", ".join(sorted(set(missing))[:10])
            self.report.note(f"{len(missing)} equipment photo(s) couldn't be fetched or read (equipment {sample})")

    @staticmethod
    def _ppe(value):
        value = text(value)
        if value.startswith("["):
            try:
                return ", ".join(str(item) for item in json.loads(value))[:255]
            except ValueError:
                pass
        return value[:255]

    def import_inductions(self):
        table, report = "inductions", self.report
        best = {}  # (user id, key) -> row
        box_rows = []
        for row in self.source.rows(table):
            report.read[table] += 1
            key = text(row.get("key"), 64)
            if key.lower() == BOX_INDUCTION_KEY:
                box_rows.append(row)
                report.skip(table, "Member Box (becomes the box-paid flag)", row["id"])
                continue
            if row.get("user_id") not in self.members:
                report.skip(table, "no such member", row["id"])
                continue
            pair = (row["user_id"], key)
            if pair in best:
                keep, drop = sorted([best[pair], row], key=self._induction_rank, reverse=True)
                report.skip(table, "a second induction for the same member and machine", drop["id"])
                best[pair] = keep
            else:
                best[pair] = row

        known = {e.induction_key for e in self.equipment.values()}
        unknown = Counter(key for _, key in best if key not in known)
        self.induction_payments = {row["id"]: row["payment_id"] for row in best.values() if row.get("payment_id")}
        batch = [
            Induction(
                member=self.members[row["user_id"]],
                category=key,
                paid=flag(row.get("paid")),
                trained_at=when(row.get("trained")),
                trainer=self.members.get(row.get("trainer_user_id")),
                is_trainer=flag(row.get("is_trainer")),
                created_at=when(row.get("created_at")) or self.now,
                legacy_id=row["id"],
            )
            for (_, key), row in best.items()
        ]
        Induction.objects.bulk_create(batch, batch_size=BATCH)
        report.imported[table] = len(batch)
        if unknown:
            report.note(
                "inductions for categories no equipment uses: " + ", ".join(f"{k} {n}" for k, n in unknown.items())
            )
        self._box_flags(box_rows)

    @staticmethod
    def _induction_rank(row):
        return (
            row.get("trained") is not None and when(row.get("trained")) is not None,
            flag(row.get("paid")),
            row["id"],
        )

    def _box_flags(self, box_rows):
        """Who gets the "box paid" flag: a paid Member Box induction whose payment really was paid (08 §8.2)."""
        paid_rows = [r for r in box_rows if flag(r.get("paid")) and r.get("user_id") in self.members]
        payment_ids = {r.get("payment_id") for r in paid_rows if r.get("payment_id")}
        payment_status = {}
        if payment_ids:
            for payment in self.source.rows("payments"):
                if payment["id"] in payment_ids:
                    payment_status[payment["id"]] = text(payment.get("status"))
        to_check = []
        for row in paid_rows:
            if payment_status.get(row.get("payment_id")) == "paid":
                self.box_paid_user_ids.append(row["user_id"])
                self.box_payments[row["user_id"]] = row.get("payment_id")
            else:
                to_check.append(row["user_id"])
        self.report.note(
            f"box paid: {len(self.box_paid_user_ids)} members get the flag; {len(to_check)} have a paid induction but "
            f"no paid payment and need checking (legacy user ids {to_check[:20]}), so the storage team ticks them"
        )

    def import_sessions(self):
        table, report = "equipment_log", self.report
        unbilled, unbilled_pence, still_open, by_device = 0, 0, 0, Counter()
        batch = []
        for row in self.source.rows(table):
            report.read[table] += 1
            equipment = self.equipment.get(text(row.get("device")))
            member = self.members.get(row.get("user_id"))
            started = when(row.get("started"))
            if equipment is None:
                by_device[text(row.get("device"))] += 1
                report.skip(table, "no equipment with that device id", row["id"])
                continue
            if member is None or started is None:
                report.skip(table, "no such member, or no start time", row["id"])
                continue
            reason = SESSION_REASONS.get(text(row.get("reason")).lower())
            if reason is None:
                report.note(f"session {row['id']}: unknown reason {row.get('reason')!r}, imported as normal use")
                reason = UsageSession.Reason.NORMAL
            session = UsageSession(
                equipment=equipment,
                member=member,
                fob=self.fobs.get(row.get("key_fob_id")),
                started_at=started,
                last_heartbeat_at=when(row.get("last_update")),
                ended_at=when(row.get("finished")),
                reason=reason,
                removed=flag(row.get("removed")),
                legacy_id=row["id"],
            )
            if session.ended_at is None:
                still_open += 1
            else:
                session.ended_by = UsageSession.EndedBy.DEVICE
                session.fee_pence = rules.session_fee_pence(equipment, session)
                # The legacy system settled its own sessions; never charge them again here.
                if session.fee_pence:
                    session.charged_at = session.ended_at
                    if not flag(row.get("billed")):
                        unbilled += 1
                        unbilled_pence += session.fee_pence
            batch.append(session)
            if len(batch) >= BATCH:
                UsageSession.objects.bulk_create(batch)
                report.imported[table] += len(batch)
                batch = []
        UsageSession.objects.bulk_create(batch)
        report.imported[table] += len(batch)
        if by_device:
            report.note(
                "sessions on unknown devices: " + ", ".join(f"{d or '(blank)'} {n}" for d, n in by_device.items())
            )
        if still_open:
            report.note(f"{still_open} sessions were still open; the hourly tidy-up will close them")
        if unbilled:
            report.note(
                f"{unbilled} finished sessions the legacy system hadn't billed would cost £{unbilled_pence / 100:.2f} "
                "now; they're marked as settled so nobody is charged at cutover. Check against the legacy billing"
            )

    # -- Payments ----------------------------------------------------------------------------------------------------

    def import_payments(self):
        """The ledger (02 §2.4): amounts in pence, linked to the charges, machine sessions and inductions they paid for.
        Then each member's credit is checked against what legacy had cached (users.cash_balance).
        """
        table, report = "payments", self.report
        charges = dict(Charge.objects.filter(legacy_id__isnull=False).values_list("legacy_id", "pk"))
        sessions = dict(UsageSession.objects.filter(legacy_id__isnull=False).values_list("legacy_id", "pk"))
        consumables, unknown_sources, unknown_statuses = Counter(), Counter(), Counter()
        unmatched_members, negative_fees = 0, 0
        batch = []
        for row in self.source.rows(table):
            report.read[table] += 1
            legacy_reason = text(row.get("reason"))
            reference = text(row.get("reference"))
            reason = PAYMENT_REASONS.get(legacy_reason)
            if reason is None:
                consumables[legacy_reason or "(blank)"] += 1
                reason = Payment.Reason.CONSUMABLE
                reference = f"{legacy_reason}:{reference}" if reference else legacy_reason
            legacy_source = text(row.get("source"))
            source = PAYMENT_SOURCES.get(legacy_source)
            if source is None:
                unknown_sources[legacy_source or "(blank)"] += 1
                source = Payment.Source.MANUAL
            legacy_status = text(row.get("status"))
            status = PAYMENT_STATUSES.get(legacy_status)
            if status is None:
                unknown_statuses[legacy_status or "(blank)"] += 1
                status = Payment.Status.CANCELLED  # legacy didn't count it towards credit either
            user_id = row.get("user_id")
            member = self.members.get(user_id)
            if member is None and user_id:
                unmatched_members += 1
            fee = pence(row.get("fee"))
            if fee < 0:
                negative_fees += 1
                fee = 0
            payment = Payment(
                member=member,
                reason=reason,
                source=source,
                status=status,
                amount_pence=pence(row.get("amount")),
                fee_pence=fee,
                source_id=text(row.get("source_id"), 255),
                reference=reference[:255],
                created_at=when(row.get("created_at")) or self.now,
                paid_at=when(row.get("paid_at")),
                legacy_id=row["id"],
            )
            if reason == Payment.Reason.SUBSCRIPTION and reference.isdigit():
                payment.charge_id = charges.get(int(reference))
            if reason == Payment.Reason.EQUIPMENT_FEE and reference.partition(":")[0].isdigit():
                payment.usage_session_id = sessions.get(int(reference.partition(":")[0]))
            batch.append(payment)
            if len(batch) >= BATCH:
                Payment.objects.bulk_create(batch)
                report.imported[table] += len(batch)
                batch = []
        Payment.objects.bulk_create(batch)
        report.imported[table] += len(batch)

        self._link_induction_payments()
        self._fail_attempted_charges()
        self._paid_until_from_charges()
        if consumables:
            report.note(
                "payments for other services, imported as consumables: "
                + ", ".join(f"{r} {n}" for r, n in consumables.most_common())
            )
        if unknown_sources:
            report.note(
                "payments from unknown sources, imported as 'recorded by an admin': "
                + ", ".join(f"{s} {n}" for s, n in unknown_sources.most_common())
            )
        if unknown_statuses:
            report.note(
                "payments with unknown statuses, imported as cancelled (not counted towards credit): "
                + ", ".join(f"{s} {n}" for s, n in unknown_statuses.most_common())
            )
        if unmatched_members:
            report.note(f"{unmatched_members} payment(s) of members not imported kept with no member")
        if negative_fees:
            report.note(f"{negative_fees} payment(s) had a negative fee, imported as no fee")
        self._check_credit()

    def _fail_attempted_charges(self):
        """A due charge whose payment failed or was cancelled, with no other payment on its way: legacy doesn't try
        again (a Direct Debit retried by hand costs a bank charge), and in the new system such a charge is failed, for
        the member to pay another way (03 §3.3, 3.6). Left as due, the first night's billing would take it again."""
        tried = Charge.objects.filter(
            status=Charge.Status.DUE,
            legacy_id__isnull=False,
            payments__status__in=(Payment.Status.FAILED, Payment.Status.CANCELLED),
        ).exclude(payments__status__in=(Payment.Status.PENDING, Payment.Status.PAID))
        count = Charge.objects.filter(pk__in=list(tried.values_list("pk", flat=True))).update(
            status=Charge.Status.FAILED
        )
        if count:
            self.report.note(f"{count} due charge(s) whose payment had failed or was cancelled imported as failed")
        self._fail_charges_tried_too_often()

    def _fail_charges_tried_too_often(self):
        """A charge legacy has tried more often than the new system would (its first attempt and `dd_retries` retries,
        03 §3.6) is failed, even with another of legacy's weekly attempts on its way: the new system would have given
        up on it, and suspended the member after their grace period. If that attempt does come through, its payment
        still marks the charge paid."""
        from django.db.models import Count, Q

        from apps.site_settings.models import SiteSettings

        allowed = 1 + SiteSettings.load().dd_retries
        tried = (
            Charge.objects.filter(
                kind=Charge.Kind.SUBSCRIPTION,
                status__in=(Charge.Status.DUE, Charge.Status.PROCESSING),
                legacy_id__isnull=False,
            )
            .annotate(failures=Count("payments", filter=Q(payments__status=Payment.Status.FAILED)))
            .filter(failures__gte=allowed)
        )
        count = Charge.objects.filter(pk__in=list(tried.values_list("pk", flat=True))).update(
            status=Charge.Status.FAILED
        )
        if count:
            self.report.note(
                f"{count} subscription charge(s) legacy had tried {allowed} or more times imported as failed (the new "
                "system tries once and retries as its settings say, then the member pays another way)"
            )

    def _paid_until_from_charges(self):
        """Paid-until no later than the new system would have it (08 §8.2): the first unpaid subscription charge since
        the member's last paid one, or a month after it if that charge's Direct Debit is on its way (03 §3.3); but never
        before a month from the day that last paid charge was paid, which is what paying it gave (03 §3.3: a charge
        paid late, by card after a cancelled Direct Debit, say, covers a month from the payment). Unless the first
        unpaid charge has failed: a failed Direct Debit puts paid-until back to the last paid charge's date + 1 month
        (`charge_failed`, 03 §3.6), however late that charge was paid.

        Legacy moves paid-until a month on each time it asks GoCardless for a payment, and back if it fails. A member
        stuck in legacy's weekly retries (each new attempt moves paid-until on again, and leaves every unpaid charge
        "processing") would be months ahead. Members whose paid-until is then further back than their grace period are
        listed: the new system suspends them at its first check."""
        from apps.site_settings.models import SiteSettings

        last_paid = defaultdict(lambda: date.min)
        paid_on = {}  # member: the day their last paid charge was paid
        for member_id, charge_date, paid in Charge.objects.filter(
            kind=Charge.Kind.SUBSCRIPTION, status=Charge.Status.PAID
        ).values_list("member_id", "charge_date", "paid_on"):
            if charge_date >= last_paid[member_id]:
                last_paid[member_id] = charge_date
                paid_on[member_id] = paid
        # Leaving members: the new system cancelled their charges not yet asked for when they started leaving (03 §3.8).
        leaving = set(Member.objects.filter(status=Member.Status.LEAVING).values_list("pk", flat=True))
        first_unpaid = {}  # member: (charge date, status)
        for member_id, charge_date, status in Charge.objects.filter(
            kind=Charge.Kind.SUBSCRIPTION,
            status__in=(Charge.Status.DUE, Charge.Status.PROCESSING, Charge.Status.FAILED),
        ).values_list("member_id", "charge_date", "status"):
            if status == Charge.Status.DUE and member_id in leaving:
                continue
            if charge_date > last_paid[member_id] and charge_date < first_unpaid.get(member_id, (date.max,))[0]:
                first_unpaid[member_id] = (charge_date, status)

        def until(member_id, unpaid, status):
            if status == Charge.Status.PROCESSING:
                return max(add_month(unpaid), add_month(paid_on.get(member_id) or date.min))
            if status == Charge.Status.FAILED:
                return unpaid  # `charge_failed`: the last paid charge's date + 1 month, which this is at most
            return max(unpaid, add_month(paid_on.get(member_id) or date.min))

        until_for = {member_id: until(member_id, *unpaid) for member_id, unpaid in first_unpaid.items()}
        # A leaving member whose last month was paid by Direct Debit keeps access to a month after its charge date plus
        # the days a Direct Debit can take to arrive, as `start_leaving` gives them (03 §3.8).
        for member_id in leaving - set(until_for):
            if last_paid[member_id] == date.min:
                continue
            by_direct_debit = Payment.objects.filter(
                charge__member_id=member_id,
                charge__kind=Charge.Kind.SUBSCRIPTION,
                charge__charge_date=last_paid[member_id],
                source=Member.PaymentMethod.DIRECT_DEBIT,
                status=Payment.Status.PAID,
            ).exists()
            if by_direct_debit:
                until_for[member_id] = add_month(last_paid[member_id]) + timedelta(days=DIRECT_DEBIT_ARRIVAL_DAYS)

        config, today = SiteSettings.load(), timezone.localdate(self.now)
        moved, overdue = [], []
        for member in Member.objects.filter(pk__in=until_for).exclude(status=Member.Status.LEFT):
            until = until_for[member.pk]
            if member.subscription_expires is None or until >= member.subscription_expires:
                continue
            member.subscription_expires = until
            moved.append(member)
            if member.status != Member.Status.SUSPENDED and (today - until).days > config.grace_days(
                member.payment_method
            ):
                overdue.append(member)
        Member.objects.bulk_update(moved, ["subscription_expires"], batch_size=BATCH)
        for member in moved:  # the copies the later steps use
            if member.legacy_id in self.members:
                self.members[member.legacy_id].subscription_expires = member.subscription_expires
        if moved:
            self.report.note(
                f"{len(moved)} member(s) paid until their first unpaid charge (a month after, if it's on its way), not "
                "legacy's later date (a payment failing, and asked for again)"
            )
        if overdue:
            self.report.note(
                "Unpaid beyond their grace period, though legacy has them paid up (suspended at the first membership "
                "check): "
                + ", ".join(
                    f"{m.legacy_id} (since {m.subscription_expires})"
                    for m in sorted(overdue, key=lambda m: m.legacy_id or 0)
                )
            )

    def _link_induction_payments(self):
        payments = dict(Payment.objects.filter(legacy_id__isnull=False).values_list("legacy_id", "pk"))
        inductions = Induction.objects.filter(legacy_id__in=self.induction_payments)
        for induction in inductions:
            induction.payment_id = payments.get(self.induction_payments[induction.legacy_id])
        Induction.objects.bulk_update(inductions, ["payment"], batch_size=BATCH)
        self._set_box_flags(payments)

    def _set_box_flags(self, payments):
        """The "box paid" flag, dated and linked as the paid Member Box payment (06 §6.2, 08 §8.2)."""
        paid_at = dict(Payment.objects.filter(pk__in=payments.values()).values_list("pk", "paid_at"))
        flagged = []
        for user_id in self.box_paid_user_ids:
            member = self.members[user_id]
            payment_id = payments.get(self.box_payments.get(user_id))
            member.box_payment_id = payment_id
            member.box_paid_at = paid_at.get(payment_id) or self.now
            flagged.append(member)
        Member.objects.bulk_update(flagged, ["box_paid_at", "box_payment"], batch_size=BATCH)

    def _check_credit(self):
        """Reconcile each member's credit with legacy's cached balance (08 §8.2)."""
        credit = credit_by_member()
        differences = []
        for legacy_id, member in self.members.items():
            legacy = self.legacy_credit.get(legacy_id, 0)
            if credit.get(member.pk, 0) != legacy:
                differences.append((legacy_id, credit.get(member.pk, 0) - legacy))
        self.credit_differences = differences
        if differences:
            sample = ", ".join(f"{i} ({d:+d}p)" for i, d in differences[:10])
            self.report.note(
                f"⚠️ credit differs from legacy's cached balance for {len(differences)} member(s), by "
                f"£{sum(d for _, d in differences) / 100:.2f} in all (legacy ids, new minus legacy: {sample})"
            )
        else:
            self.report.note("credit matches legacy's cached balance for every member")

    # -- The door log -----------------------------------------------------------------------------------------------

    def import_access_log(self):
        table, report = "access_log", self.report
        responses, services = Counter(), Counter()
        batch = []
        for row in self.source.rows(table):
            report.read[table] += 1
            response = text(row.get("response"))
            responses[response] += 1
            service = text(row.get("service"))
            device = self.devices.get(service)
            if device is None:
                services[service] += 1
            if response == "200":
                kind, reason = AccessEvent.Kind.ENTRY, ""
            elif response == "402":
                # "Not a keyholder": the member tapped but wasn't let in. Now a check-in, giving attendance (05 §5.2).
                kind, reason = AccessEvent.Kind.CHECK_IN, "not_keyholder"
            else:
                kind, reason = AccessEvent.Kind.REFUSED, f"legacy_{response or 'unknown'}"
            occurred = when(row.get("created_at")) or self.now
            batch.append(
                AccessEvent(
                    kind=kind,
                    member=self.members.get(row.get("user_id")),
                    fob=self.fobs.get(row.get("key_fob_id")),
                    device=device,
                    reason=reason,
                    occurred_at=occurred,
                    received_at=occurred,
                    delayed=flag(row.get("delayed")),
                )
            )
            if len(batch) >= BATCH:
                AccessEvent.objects.bulk_create(batch)
                report.imported[table] += len(batch)
                batch = []
        AccessEvent.objects.bulk_create(batch)
        report.imported[table] += len(batch)
        if responses:
            report.note("door log responses: " + ", ".join(f"{r or '(blank)'} {n}" for r, n in responses.most_common()))
        if services:
            report.note(
                "door log services with no device: " + ", ".join(f"{s or '(blank)'} {n}" for s, n in services.items())
            )

    # -- Proposals ---------------------------------------------------------------------------------------------------

    def import_proposals(self):
        """Proposals and their votes (06 §6.3). Legacy's totals are counted again from the votes (it didn't keep the
        neutral count) under legacy's rule: no quorum, passed if more for than against. Proposals that have started
        count as already announced, so the import emails nobody; one still to come is announced when it opens.
        """
        from apps.proposals.models import Proposal, Vote

        report, now = self.report, self.now
        proposals = {}
        for row in self.source.rows("proposals"):
            report.read["proposals"] += 1
            start, end = day(row.get("start_date")), day(row.get("end_date"))
            if start is None or end is None or end < start:
                report.skip("proposals", "missing or impossible dates", row["id"])
                continue
            proposal = Proposal(
                legacy_id=row["id"],
                title=text(row.get("title"), 100) or "(untitled)",
                description=text(row.get("description")),
                start_date=start,
                end_date=end,
                created_by=self.members.get(row.get("user_id")),
                created_at=when(row.get("created_at")) or now,
            )
            if proposal.has_started(now):
                proposal.opened_at, proposal.opening_posted = proposal.opens_at, True
            proposals[row["id"]] = (proposal, row)
        Proposal.objects.bulk_create([proposal for proposal, _ in proposals.values()])

        votes = {}  # (legacy proposal id, member pk) -> Vote; a later row replaces an earlier one, as legacy did
        vote_rows = {}  # the same key -> the legacy id of the row kept
        for row in self.source.rows("proposal_votes"):
            report.read["proposal_votes"] += 1
            found, member = proposals.get(row.get("proposal_id")), self.members.get(row.get("user_id"))
            if found is None or member is None:
                report.skip("proposal_votes", "no such proposal or member", row["id"])
                continue
            abstain = flag(row.get("abstain"))
            try:
                choice = None if abstain else int(str(row.get("vote")).replace("+", ""))
            except ValueError:
                choice = 99
            if not abstain and choice not in (1, 0, -1):
                report.skip("proposal_votes", "not a vote", row["id"])
                continue
            key = (row["proposal_id"], member.pk)
            if key in vote_rows:
                report.skip("proposal_votes", "replaced by the member's later vote", vote_rows[key])
            vote_rows[key] = row["id"]
            votes[key] = Vote(
                proposal=found[0],
                member=member,
                choice=choice,
                abstain=abstain,
                voted_at=when(row.get("updated_at")) or when(row.get("created_at")) or now,
            )
        Vote.objects.bulk_create(votes.values(), batch_size=500)
        report.imported["proposals"], report.imported["proposal_votes"] = len(proposals), len(votes)

        different = []
        for proposal, row in proposals.values():
            if not proposal.has_closed(now):
                continue
            mine = [vote for (legacy_id, _), vote in votes.items() if legacy_id == row["id"]]
            proposal.votes_for = sum(1 for v in mine if v.choice == 1)
            proposal.votes_neutral = sum(1 for v in mine if v.choice == 0)
            proposal.votes_against = sum(1 for v in mine if v.choice == -1)
            proposal.abstentions = sum(1 for v in mine if v.abstain)
            proposal.quorum_percent, proposal.quorum_met = 0, True
            proposal.passed = proposal.votes_for > proposal.votes_against
            proposal.counted_at, proposal.result_posted = proposal.closes_at, True
            proposal.save()
            if flag(row.get("processed")) and (row.get("votes_for"), row.get("votes_against")) != (
                proposal.votes_for,
                proposal.votes_against,
            ):
                different.append(str(row["id"]))
        if different:
            report.note("proposals whose recount differs from legacy's totals: " + ", ".join(different))

    # -- Expenses ----------------------------------------------------------------------------------------------------

    def import_expenses(self):
        """Expense claims (06 §6.4), linked to the credit legacy paid for each approved one (a payment from
        "reimbursement" whose source id is the expense's id). Receipts are copied from legacy's S3 bucket when a photo
        source is given; otherwise legacy's path is kept on the expense.
        """
        from apps.expenses.models import Expense

        table, report = "expenses", self.report
        categories = {c.value for c in Expense.Category}
        credits = {
            p.source_id: p
            for p in Payment.objects.filter(source=Payment.Source.REIMBURSEMENT, legacy_id__isnull=False)
            .exclude(source_id="")
            .select_related("member")
        }
        imported, unpaid, receipts, missing_receipts, odd_categories = 0, [], Counter(), [], Counter()
        for row in self.source.rows(table):
            report.read[table] += 1
            member = self.members.get(row.get("user_id"))
            amount = int(row.get("amount") or 0)  # legacy kept expenses in pence
            if member is None:
                report.skip(table, "no such member", row["id"])
                continue
            if amount <= 0:
                report.skip(table, "no amount", row["id"])
                continue
            category = text(row.get("category")).lower()
            if category not in categories:
                odd_categories[category or "(blank)"] += 1
                category = Expense.Category.OTHER
            if flag(row.get("approved")):
                status = Expense.Status.APPROVED
            elif flag(row.get("declined")):
                status = Expense.Status.DECLINED
            else:
                status = Expense.Status.WAITING
            payment = credits.get(str(row["id"]))
            if payment is not None and payment.member_id != member.pk:
                payment = None
            if status == Expense.Status.APPROVED and payment is None:
                unpaid.append(row["id"])
            decided = status != Expense.Status.WAITING
            expense = Expense(
                legacy_id=row["id"],
                member=member,
                category=category,
                description=text(row.get("description"), 1000) or "(no description)",
                amount_pence=amount,
                spent_on=day(row.get("expense_date")) or day(row.get("created_at")) or self.now.date(),
                submitted_at=when(row.get("created_at")) or self.now,
                status=status,
                decided_by=self.members.get(row.get("approved_by_user")) if decided else None,
                decided_at=(when(row.get("updated_at")) or self.now) if decided else None,
                payment=payment if status == Expense.Status.APPROVED else None,
            )
            path = text(row.get("file"), 255)
            data = self.photos.fetch_receipt(path) if (self.photos is not None and path) else None
            if data is not None:
                receipts["found"] += 1
                if self.photos.save:
                    suffix = ".pdf" if data.startswith(b"%PDF-") else ".png" if data.startswith(b"\x89PNG") else ".jpg"
                    store_once(expense.receipt, data, "expense-receipts", suffix)
            elif path:
                expense.legacy_receipt = path
                if self.photos is not None:
                    missing_receipts.append(row["id"])
            expense.save()
            imported += 1
        report.imported[table] = imported
        if receipts or missing_receipts:
            verb = "copied" if self.photos.save else "found (dry run: not copied)"
            report.note(f"expense receipts {verb}: {receipts['found']}; couldn't fetch {len(missing_receipts)}")
        elif self.photos is None and imported:
            report.note("expense receipts not copied: run with --photos-from to copy them")
        if unpaid:
            sample = ", ".join(str(i) for i in unpaid[:10])
            report.note(f"⚠️ {len(unpaid)} approved expense(s) with no reimbursement payment (legacy ids {sample})")
        if odd_categories:
            report.note(
                "expense categories not on the list, imported as 'other': "
                + ", ".join(f"{c} {n}" for c, n in odd_categories.items())
            )

    def list_not_imported(self):
        waiting = [f"{table} ({self.source.count(table)} rows, {why})" for table, why in NOT_IMPORTED_YET]
        if waiting:
            self.report.note("not imported yet: " + "; ".join(waiting))
        self.report.note("never imported (dropped or replaced): " + ", ".join(NEVER_IMPORTED))

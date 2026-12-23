"""
Values the trustees can change without a code change (spec 02 §2.8).

One row (`SiteSettings.load()`) with one typed field per setting, so each value is validated and has a label and
help text in the admin. Every change is recorded in `SettingChange` (who, when, old and new value).

To add a setting: add a field here with the current value as its default, add it to a group in GROUPS, make a
migration, and read it with `SiteSettings.load().<field>` where the constant used to be. Money fields end in
`_pence` (the admin shows them in pounds); add settings only when something uses them.

Settings are read from the database each time (one quick query), so a change applies at once, on every server.
"""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


def whole_pounds(pence):
    if pence % 100:
        raise ValidationError("Enter whole pounds.")


class SiteSettings(models.Model):
    # --- the site ---
    space_name = models.CharField(
        "space name", max_length=100, default="Build Brighton", help_text="Shown on every page and in emails."
    )

    # --- membership (03) ---
    minimum_subscription_pence = models.PositiveIntegerField(
        "minimum monthly subscription",
        default=2500,
        validators=[MinValueValidator(100), whole_pounds],
        help_text="The least a member can choose to pay each month when joining or changing their amount "
        "(03 §3.1, §3.7). Members already paying less keep their amount until they change it.",
    )

    admin_minimum_subscription_pence = models.PositiveIntegerField(
        "minimum monthly subscription an admin can set",
        default=500,
        validators=[MinValueValidator(100), whole_pounds],
        help_text="Admins may set a member's amount below the usual minimum, down to this (03 §3.7).",
    )

    public_member_directory = models.BooleanField(
        "show the member list to visitors who aren't logged in",
        default=False,
        help_text="Members who chose a private profile are never shown to visitors. Logged-in members always see "
        "the list (06 §6.1). Legacy showed it to everyone; whether to keep that is a trustee decision (01 §1.7).",
    )

    # --- logging in (06 §6.11) ---
    admins_need_two_factor = models.BooleanField(
        "admins must use two-factor login",
        default=False,
        help_text="When on, anyone who can use the admin site must set up two-factor login (an authenticator app) "
        "before they can open it. Any member can turn two-factor login on for themselves.",
    )

    # --- Discord (06 §6.14) ---
    discord_welcome_message = models.TextField(
        "Discord welcome message",
        max_length=2000,
        blank=True,
        default="Welcome to {space}, {mention}! Please read #rules, then pick the topic channels you're interested "
        "in from Channels & Roles.",
        help_text="Posted in the welcome channel when BBMS adds a new member to the server. {mention} notifies "
        "them; {name} is their full name, {first_name} their first name, {space} the space's name. Discord's own "
        "formatting works, e.g. <#channel id> links a channel. Up to 2,000 characters; empty for no message.",
    )

    # --- who's in the space (06 §6.7) ---
    occupancy_timeout_hours = models.PositiveSmallIntegerField(
        "count a member as gone after (hours without fob activity)",
        default=4,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
        help_text="Tapping out is a courtesy, so someone who didn't is taken to have left this long after their "
        "last tap or machine use.",
    )
    occupancy_reset_hour = models.PositiveSmallIntegerField(
        "everyone is counted as gone at (hour of the day)",
        default=4,
        validators=[MaxValueValidator(23)],
        help_text="0 to 23, UK time. 4 means 4am.",
    )
    public_occupancy_count = models.BooleanField(
        "show visitors how many people are in the space",
        default=False,
        help_text="A number only, never names: on the home page for visitors who aren't logged in, and at "
        "/occupancy.json for the space's website. Logged-in members always see who's in.",
    )

    # --- vouching for trusted status (05 §5.10) ---
    vouch_active_days = models.PositiveSmallIntegerField(
        "members can vouch if their fob was used within (days)",
        default=30,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="A door tap, check-in, exit tap or machine session this recently makes a member active, so they "
        "can vouch for members waiting for trusted status. Vouches they've already made keep counting.",
    )
    vouch_threshold = models.PositiveSmallIntegerField(
        "tell the trustees when a member's vouching score reaches",
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(50)],
        help_text="The score is vouches minus concerns. Reaching it only notifies the trustees (once per member); "
        "trusted status stays their decision.",
    )

    # --- expenses (06 §6.4) ---
    expense_maximum_pence = models.PositiveIntegerField(
        "largest expense a member can claim",
        default=100_000,
        validators=[MinValueValidator(100), MaxValueValidator(1_000_000)],
        help_text="Legacy's limit was £1,000. Bigger spending should be agreed with the trustees first.",
    )

    # --- proposals (06 §6.3) ---
    proposal_quorum_percent = models.PositiveSmallIntegerField(
        "quorum for proposals (% of members who can vote)",
        default=0,
        validators=[MaxValueValidator(100)],
        help_text="A proposal passes only if at least this share of the members who could vote when it opened "
        "voted (abstaining counts as voting), and more voted for than against. 0 for no quorum. Set it from the "
        "constitution. A change applies to proposals that open after it.",
    )

    # --- billing (03 §3.5-3.6) ---
    grace_direct_debit_days = models.PositiveIntegerField(
        "grace period for Direct Debit payers (days)",
        default=10,
        validators=[MaxValueValidator(366)],
        help_text="How long after their paid-until date a member is suspended (03 §3.5).",
    )
    grace_standing_order_days = models.PositiveIntegerField(
        "grace period for standing order payers (days)",
        default=45,
        validators=[MaxValueValidator(366)],
        help_text="Standing orders only reach BBMS when the treasurer imports a bank statement, so this allows for a "
        "monthly import plus two weeks. (Legacy allowed six months: 183 days.)",
    )
    grace_other_days = models.PositiveIntegerField(
        "grace period for everyone else (days)",
        default=7,
        validators=[MaxValueValidator(366)],
        help_text="Members paying from credit, by cash, and so on.",
    )
    suspended_to_left_days = models.PositiveIntegerField(
        "suspended members are marked as left after (days)",
        default=30,
        validators=[MinValueValidator(2), MaxValueValidator(366)],
        help_text="At least 2. A late subscription payment before then re-activates them, lockers and all (03 §3.6).",
    )

    class RetryMode(models.TextChoices):
        BBMS = "bbms", "BBMS retries"
        GOCARDLESS = "gocardless", "Let GoCardless retry (Success+)"

    dd_retry_mode = models.CharField(
        "who retries a failed Direct Debit",
        max_length=20,
        choices=RetryMode.choices,
        default=RetryMode.BBMS,
        help_text="Choose GoCardless only if the account has automatic retries (Success+). BBMS never re-bills a "
        "failed Direct Debit as a new payment (03 §3.6).",
    )
    dd_retries = models.PositiveSmallIntegerField(
        "retries by BBMS",
        default=1,
        validators=[MaxValueValidator(3)],
        help_text="How many times BBMS asks GoCardless to try a failed payment again. Only for failures worth "
        "retrying, such as not enough money in the account.",
    )
    dd_retry_after_days = models.PositiveSmallIntegerField(
        "days before BBMS retries",
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(30)],
    )

    # --- fixed prices (04 §4.1) ---
    key_deposit_pence = models.PositiveIntegerField(
        "key deposit",
        default=1500,
        validators=[MinValueValidator(1)],
        help_text="For the physical key that gives 24-hour access (02 §2.2). New payments only.",
    )
    box_fee_pence = models.PositiveIntegerField(
        "box fee",
        default=1500,
        validators=[MinValueValidator(1)],
        help_text="One-off, non-refundable fee for a member's storage box (06 §6.2). New payments only.",
    )

    # --- paying by card or Direct Debit (04 §4.2-4.3) ---
    top_up_minimum_pence = models.PositiveIntegerField(
        "smallest credit top-up by card or Direct Debit",
        default=500,
        validators=[MinValueValidator(100)],
        help_text="Stripe and GoCardless take a fixed fee on every payment, so small top-ups cost the space "
        "proportionally more.",
    )
    top_up_maximum_pence = models.PositiveIntegerField(
        "largest credit top-up by card or Direct Debit",
        default=20000,
        validators=[MinValueValidator(100), MaxValueValidator(100_000)],
    )

    # --- machines (05 §5.3, §5.6) ---
    minimum_session_minutes = models.PositiveIntegerField(
        "minimum charge for a machine session (minutes)",
        default=15,
        validators=[MinValueValidator(0), MaxValueValidator(240)],
        help_text="A charged session costs at least this much time. Sessions of 60 seconds or less are always free.",
    )
    machine_credit_limit_pence = models.PositiveIntegerField(
        "credit below zero still allowed to start a machine session",
        default=500,
        validators=[MaxValueValidator(10_000)],
        help_text="A member can start a charged session while their credit is above minus this amount (04 §4.1). "
        "A session that has started is always charged in full, even if that takes credit lower.",
    )

    # --- fob readers (05 §5.4) ---
    reader_check_in_seconds = models.PositiveIntegerField(
        "how often v2 readers check in (seconds)",
        default=300,
        validators=[MinValueValidator(60), MaxValueValidator(3600)],
        help_text="Also how quickly readers notice a lost fob or a revoked member.",
    )
    session_heartbeat_seconds = models.PositiveIntegerField(
        "how often machine readers report a session in use (seconds)",
        default=60,
        validators=[MinValueValidator(15), MaxValueValidator(600)],
    )

    # --- key fobs (05 §5.1) ---
    max_active_fobs = models.PositiveIntegerField(
        "active fobs a member may hold",
        default=2,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="Fobs are free. A lost fob doesn't count.",
    )
    fob_enrolment_seconds = models.PositiveIntegerField(
        "how long a reader waits for a new fob to be tapped (seconds)",
        default=60,
        validators=[MinValueValidator(15), MaxValueValidator(600)],
        help_text='The window opened by "Tap new fob on a reader" on a member\'s admin page.',
    )

    # --- privacy (03 §3.1) ---
    id_document_max_age_days = models.PositiveIntegerField(
        "delete unchecked proofs of identity after (days)",
        default=30,
        validators=[MinValueValidator(1), MaxValueValidator(90)],
        help_text="Uploads a trustee hasn't checked by then are deleted.",
    )

    # --- storage (06 §6.2) ---
    lockers_per_member = models.PositiveSmallIntegerField(
        "lockers each member may rent",
        default=1,
        validators=[MaxValueValidator(20)],
        help_text="Trustees can give an individual member a different limit, with a reason (Storage → member's "
        "locker limits). Lowering it doesn't take lockers away from anyone.",
    )

    # --- Moodle (06 §6.12) ---
    moodle_url = models.URLField(
        "Moodle's address",
        blank=True,
        help_text="The online training site, e.g. https://moodle.example.com (no slash at the end). Empty: the course "
        'links, "check now" and "Log in with BBMS" are switched off.',
    )

    # --- the general induction course (05 §5.9, decided 2026-12-03) ---
    general_induction_course = models.PositiveIntegerField(
        "general induction course (Moodle course id)",
        null=True,
        blank=True,
        help_text="Empty until the course exists on Moodle. Setting it starts the grace period for members whose "
        "induction was assumed by the legacy import, and new members then need the course as well as the in-person "
        "induction.",
    )
    general_induction_course_since = models.DateField(
        null=True, blank=True, editable=False, help_text="When the course was set (set automatically)."
    )
    # Shown to a member who chooses to pay by standing order (03 §3.7). Empty: they're asked to contact a trustee.
    bank_account_name = models.CharField(
        "standing orders: account name", max_length=100, blank=True, help_text="The space's bank account's name."
    )
    bank_sort_code = models.CharField("standing orders: sort code", max_length=8, blank=True, help_text="e.g. 12-34-56")
    bank_account_number = models.CharField("standing orders: account number", max_length=8, blank=True)
    induction_course_entries = models.PositiveSmallIntegerField(
        "entries allowed before the general induction course is required",
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text="For members whose induction was assumed by the legacy import: days on which the door let them in "
        "after the course was set, before the door needs the course. An admin can give a member more.",
    )

    fire_watch_minutes = models.PositiveSmallIntegerField(
        "fire watch: minutes after hot work",
        default=60,
        validators=[MinValueValidator(10), MaxValueValidator(240)],
        help_text="The insurers' rule: someone stays, and checks for fire, this long after hot work ends (05 §5.11).",
    )
    fire_watch_give_up_minutes = models.PositiveSmallIntegerField(
        "fire watch: give up after (minutes)",
        default=180,
        validators=[MinValueValidator(30), MaxValueValidator(1440)],
        help_text='If nobody does the check this long after it\'s due, the watch ends as "not confirmed" and the '
        "fire safety role is told.",
    )

    # How the admin groups them.
    GROUPS = (
        ("The site", ("space_name",)),
        ("Membership", ("minimum_subscription_pence", "admin_minimum_subscription_pence")),
        (
            "Billing",
            (
                "grace_direct_debit_days",
                "grace_standing_order_days",
                "grace_other_days",
                "suspended_to_left_days",
                "dd_retry_mode",
                "dd_retries",
                "dd_retry_after_days",
            ),
        ),
        ("Standing orders", ("bank_account_name", "bank_sort_code", "bank_account_number")),
        ("Prices", ("key_deposit_pence", "box_fee_pence")),
        ("Credit top-ups", ("top_up_minimum_pence", "top_up_maximum_pence")),
        ("Machines", ("minimum_session_minutes", "machine_credit_limit_pence")),
        ("Key fobs", ("max_active_fobs", "fob_enrolment_seconds")),
        ("Fob readers", ("reader_check_in_seconds", "session_heartbeat_seconds")),
        ("Storage", ("lockers_per_member",)),
        ("Proposals", ("proposal_quorum_percent",)),
        ("Expenses", ("expense_maximum_pence",)),
        ("Who's in", ("occupancy_timeout_hours", "occupancy_reset_hour", "public_occupancy_count")),
        ("Vouching", ("vouch_active_days", "vouch_threshold")),
        ("Privacy", ("id_document_max_age_days", "public_member_directory")),
        ("Logging in", ("admins_need_two_factor",)),
        ("Discord", ("discord_welcome_message",)),
        ("Moodle", ("moodle_url",)),
        ("General induction", ("general_induction_course", "induction_course_entries")),
        ("Fire watch", ("fire_watch_minutes", "fire_watch_give_up_minutes")),
    )

    class Meta:
        verbose_name = "settings"
        verbose_name_plural = "settings"

    def __str__(self):
        return "Settings"

    def save(self, *args, **kwargs):
        self.pk = 1  # there is only ever one row
        # The grace period for assumed inductions counts from the day the course was set (05 §5.9).
        if self.general_induction_course and not self.general_induction_course_since:
            self.general_induction_course_since = timezone.localdate()
        elif not self.general_induction_course:
            self.general_induction_course_since = None
        stored = SiteSettings.objects.filter(pk=1).values("minimum_session_minutes").first()
        super().save(*args, **kwargs)
        if stored and stored["minimum_session_minutes"] != self.minimum_session_minutes:
            # Machine readers show the minimum charge: tell them their machine's details changed (09 §9.4).
            from apps.equipment.models import Equipment

            Equipment.objects.update(config_version=models.F("config_version") + 1)

    @classmethod
    def load(cls) -> "SiteSettings":
        settings_row, _ = cls.objects.get_or_create(pk=1)
        return settings_row

    @property
    def minimum_subscription_pounds(self) -> int:
        return self.minimum_subscription_pence // 100

    def grace_days(self, payment_method: str) -> int:
        """The grace period for a payment method (03 §3.5)."""
        if payment_method == "gocardless-variable":
            return self.grace_direct_debit_days
        if payment_method == "standing-order":
            return self.grace_standing_order_days
        return self.grace_other_days

    @property
    def minimum_session(self) -> timedelta:
        return timedelta(minutes=self.minimum_session_minutes)

    @property
    def id_document_max_age(self) -> timedelta:
        return timedelta(days=self.id_document_max_age_days)

    def display(self, name) -> str:
        """A setting's value as people read it: money in pounds."""
        value = getattr(self, name)
        return f"£{value / 100:.2f}" if name.endswith("_pence") else str(value)


class SettingChange(models.Model):
    """The audit log for settings (02 §2.8: changes are audit-logged)."""

    setting = models.CharField(max_length=100)
    old_value = models.CharField(max_length=255)
    new_value = models.CharField(max_length=255)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-changed_at"]

    def __str__(self):
        return f"{self.setting}: {self.old_value} → {self.new_value}"

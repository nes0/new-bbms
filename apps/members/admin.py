from datetime import timedelta

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from . import changes, email_confirmation, notices
from .models import Address, IdCheck, Member, MemberChange

# IdDocument is deliberately NOT registered: the uploads are only seen through the ID check pages, which log each
# view and delete the documents once checked (spec 03 §3.1).


class MemberCreationForm(UserCreationForm):
    class Meta:
        model = Member
        fields = ("email", "given_name", "family_name")


class MemberChangeForm(UserChangeForm):
    email_confirmed = forms.BooleanField(
        required=False,
        label="Email address confirmed",
        help_text="Without it a member can't pay, be signed off, use the door key or log in to Moodle (03 §3.1). "
        "Untick to withdraw it; tick to reinstate it. Changing the email address clears it.",
    )

    box_paid = forms.BooleanField(
        required=False,
        label="Box paid",
        help_text="Whether they've paid the one-off box fee (06 §6.2). Paying through BBMS ticks it. Tick it for a "
        "fee paid outside BBMS; untick it to clear it. Either way give a reason below.",
    )
    box_reason = forms.CharField(
        required=False,
        label="Reason for the box change",
        max_length=255,
        help_text="Needed to tick or untick the box flag. Kept in the storage log.",
    )

    class Meta:
        model = Member
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email_confirmed"].initial = self.instance.email_verified
        self.fields["box_paid"].initial = self.instance.box_paid

    def clean(self):
        cleaned = super().clean()
        if "box_paid" in self.changed_data and not cleaned.get("box_reason"):
            self.add_error("box_reason", "Say why: how the fee was paid, or why the flag is being cleared.")
        # A key holder must be trusted, have had their general induction confirmed (02 §2.2, 05 §5.9) and their proof
        # of identity checked (03 §3.1, decided 2026-11-10); the door also needs a photo (05 §5.2). Checked when key
        # holder is ticked, so existing key holders can still be edited.
        if cleaned.get("key_holder") and "key_holder" in self.changed_data:
            if not cleaned.get("trusted"):
                self.add_error("key_holder", "Only a trusted member can be a key holder: tick Trusted first.")
            elif self.instance.pk and not self.instance.induction_confirmed:
                self.add_error(
                    "key_holder",
                    "Their general induction must be confirmed first (Inductions page) before they get a key.",
                )
            elif self.instance.pk and not self.instance.id_checked:
                self.add_error(
                    "key_holder",
                    "A trustee must check their proof of identity first (ID checks page) before they get a key.",
                )
        return cleaned

    def clean_monthly_subscription_pence(self):
        """Admins may go below the usual minimum, down to the admin minimum (03 §3.7)."""
        from apps.site_settings.models import SiteSettings

        pence = self.cleaned_data.get("monthly_subscription_pence")
        minimum = SiteSettings.load().admin_minimum_subscription_pence
        if pence is not None and pence < minimum:
            raise forms.ValidationError(f"At least {minimum}p (£{minimum // 100}).")
        return pence


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    """Address changes waiting for approval (03 §3.9): filter by "approved: No" to see the queue."""

    list_display = ("member", "__str__", "approved", "created_at")
    list_filter = ("approved",)
    search_fields = ("member__email", "member__given_name", "member__family_name", "postcode")
    autocomplete_fields = ("member",)
    actions = ["approve", "decline"]

    @admin.action(description="Approve the selected addresses (replaces the member's old address)")
    def approve(self, request, queryset):
        count = 0
        for address in queryset.filter(approved=False):
            address.approve()
            notices.address_approved(address.member)
            count += 1
        self.message_user(request, f"Approved {count} address(es).")

    @admin.action(description="Decline the selected address changes (deletes them)")
    def decline(self, request, queryset):
        waiting = queryset.filter(approved=False)
        members = list(Member.objects.filter(pk__in=waiting.values("member")))
        deleted, _ = waiting.delete()
        for member in members:
            notices.address_declined(member)
        self.message_user(request, f"Declined {deleted} address change(s).")


class AddressInline(admin.StackedInline):
    """Ticking "approved" on a waiting address makes it the member's address (the old one is deleted); deleting a
    waiting one declines it (03 §3.9).
    """

    model = Address
    extra = 0
    fields = (("line_1", "line_2"), ("line_3", "line_4"), "postcode", "approved", "created_at")
    readonly_fields = ("created_at",)


class MemberChangeInline(admin.TabularInline):
    """The member's audit log (03 §3.9). Written by apps/members/changes.py, so read-only."""

    model = MemberChange
    fk_name = "member"
    extra = 0
    fields = ("changed_at", "field", "old_value", "new_value", "changed_by")
    readonly_fields = fields
    can_delete = False
    verbose_name_plural = "Audit log"

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class PhotoFilter(admin.SimpleListFilter):
    """Includes the "trusted members missing photos" report (03 §3.9): trusted members with neither an approved
    photo nor one on the wall, so a key would not open the door for them (05 §5.2).
    """

    title = "photo"
    parameter_name = "photo"

    def lookups(self, request, model_admin):
        return [
            ("trusted-missing", "Trusted, with no photo"),
            ("approved", "Approved photo"),
            ("wall", "Photo on the wall"),
            ("none", "No photo"),
        ]

    def queryset(self, request, queryset):
        no_photo = queryset.filter(photo_approved=False, photo_on_wall=False)
        return {
            "trusted-missing": no_photo.filter(trusted=True).exclude(status=Member.Status.LEFT),
            "approved": queryset.filter(photo_approved=True),
            "wall": queryset.filter(photo_on_wall=True),
            "none": no_photo,
        }.get(self.value(), queryset)


class EmailFilter(admin.SimpleListFilter):
    """Who still needs to confirm their email address (03 §3.1)."""

    title = "email address"
    parameter_name = "email"

    def lookups(self, request, model_admin):
        return [("confirmed", "Confirmed"), ("unconfirmed", "Not confirmed")]

    def queryset(self, request, queryset):
        if self.value() == "confirmed":
            return queryset.filter(email_verified_at__isnull=False)
        if self.value() == "unconfirmed":
            return queryset.filter(email_verified_at__isnull=True)
        return queryset


class BoxFilter(admin.SimpleListFilter):
    """Who has paid for a box, for the storage team (06 §6.2): those who've left have a labelled box to clear."""

    title = "box"
    parameter_name = "box"

    def lookups(self, request, model_admin):
        return [("paid", "Box paid"), ("left", "Box paid, but left (clear their box)"), ("none", "No box")]

    def queryset(self, request, queryset):
        if self.value() == "paid":
            return queryset.filter(box_paid_at__isnull=False)
        if self.value() == "left":
            return queryset.filter(box_paid_at__isnull=False, status=Member.Status.LEFT)
        if self.value() == "none":
            return queryset.filter(box_paid_at__isnull=True)
        return queryset


@admin.register(Member)
class MemberAdmin(UserAdmin):
    form = MemberChangeForm
    add_form = MemberCreationForm
    inlines = [AddressInline]  # other apps add theirs (fobs, lockers, charges); the audit log goes last, below
    change_form_template = "admin/members/member/change_form.html"
    change_list_template = "admin/members/member/change_list.html"

    list_display = (
        "full_name",
        "email",
        "email_confirmed",
        "status",
        "payment_method",
        "subscription_expires",
        "date_joined",
    )
    list_filter = (
        "status",
        "payment_method",
        "trusted",
        "key_holder",
        PhotoFilter,
        EmailFilter,
        BoxFilter,
        "banned",
        "is_staff",
    )
    actions = ["revoke_email_confirmation", "reinstate_email_confirmation"]
    search_fields = ("email", "given_name", "family_name")
    ordering = ("given_name", "family_name")
    # The mandate comes from GoCardless; a status change by hand doesn't send the emails or cancel charges, so the
    # billing jobs and the member's own pages are the usual way to change it.
    readonly_fields = (
        "legacy_id",
        "date_joined",
        "updated_at",
        "last_login",
        "mandate_id",
        "paypal_subscription_id",
        "discord_user_id",
        "discord_username",
        "discord_on_server",
        "discord_welcome_due",
        "suspended_at",
        "inducted_by",
        "inducted_at",
        "email_verified_at",
        "box_paid_at",
        "box_payment",
        "attendance",
        "vouches",
        "two_factor_login",
    )

    fieldsets = (
        (None, {"fields": ("email", "email_confirmed", "email_verified_at", "password", "two_factor_login")}),
        ("Personal details", {"fields": ("given_name", "family_name", "phone", "emergency_contact")}),
        (
            "Membership",
            {
                "fields": (
                    "status",
                    "monthly_subscription_pence",
                    "payment_method",
                    "payment_day",
                    "subscription_expires",
                    "mandate_id",
                    "paypal_email",
                    "paypal_subscription_id",
                    "discord_username",
                    "discord_user_id",
                    "discord_on_server",
                    "discord_welcome_due",
                    "discord_exempt",
                    "suspended_at",
                    "founder",
                    "induction_completed",
                    "inducted_by",
                    "inducted_at",
                    "induction_assumed",
                    "induction_extra_entries",
                    "rules_agreed_at",
                    "profile_private",
                )
            },
        ),
        (
            "Access",
            {
                "description": "Changes here are written to the audit log at the bottom of the page. Making someone "
                "trusted emails them.",
                "fields": ("attendance", "vouches", "trusted", "key_holder", "photo_approved", "photo_on_wall"),
            },
        ),
        ("Storage", {"fields": ("box_paid", "box_paid_at", "box_payment", "box_reason")}),
        ("Banned", {"classes": ("collapse",), "fields": ("banned", "banned_at", "banned_reason")}),
        ("Admin", {"fields": ("notes", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Record", {"classes": ("collapse",), "fields": ("legacy_id", "date_joined", "updated_at", "last_login")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "given_name", "family_name", "password1", "password2")}),
    )

    @admin.display(description="Attendance")
    def attendance(self, member):
        """Visits (days the member's fob was used) and hours in, to help decide on trust and a key (05 §5.10)."""
        from apps.access import attendance  # not at the top: apps.access uses this app's models

        if member.pk is None:
            return "-"
        record = attendance.attendance(member)
        if not record.visits:
            return "No visits yet"
        four_weeks = record.since(timezone.localdate() - timedelta(weeks=4))
        hours = attendance.hours_in(attendance.stays([member.pk]).get(member.pk, []))
        return format_html(
            "{} visit{} from {} to {}; {} in the last 4 weeks; about {} hours in",
            record.visits,
            "" if record.visits == 1 else "s",
            f"{record.first:%-d %b %Y}",
            f"{record.last:%-d %b %Y}",
            four_weeks,
            f"{hours:.0f}",
        )

    @admin.display(description="Vouches")
    def vouches(self, member):
        """Who vouched for or raised a concern about this member, and the history (05 §5.10)."""
        from django.template.loader import render_to_string

        from apps.vouching import vouching  # not at the top: apps.vouching uses this app's models

        if member.pk is None:
            return "-"
        summary = vouching.summaries([member.pk])[member.pk]
        history = list(vouching.history(member))
        if not summary and not history:
            return "None"
        return render_to_string("admin/members/member/_vouches.html", {"summary": summary, "history": history})

    @admin.display(description="Two-factor login")
    def two_factor_login(self, member):
        from apps.signin import two_factor

        if not member.pk or not two_factor.is_on(member):
            return "Off"
        left = two_factor.recovery_codes_left(member)
        return format_html(
            'On, {} recovery code{} left. <a href="{}">Switch it off</a> if they\'ve lost their phone.',
            left,
            "" if left == 1 else "s",
            reverse("admin:members_member_two_factor_off", args=[member.pk]),
        )

    def get_urls(self):
        review = path("key-review/", self.admin_site.admin_view(self.key_review), name="members_member_key_review")
        two_factor_off = path(
            "<path:object_id>/two-factor-off/",
            self.admin_site.admin_view(self.two_factor_off),
            name="members_member_two_factor_off",
        )
        return [review, two_factor_off, *super().get_urls()]

    def two_factor_off(self, request, object_id):
        """Switch off a member's two-factor login when they've lost their phone and their recovery codes (06 §6.11).
        A page to confirm first, as it lets someone log in with the password alone. The member is told."""
        from apps.signin import two_factor

        member = self.get_object(request, object_id)
        if member is None:
            raise Http404
        if not self.has_change_permission(request, member):
            raise PermissionDenied
        back = reverse("admin:members_member_change", args=[member.pk])
        if not two_factor.is_on(member):
            self.message_user(request, f"Two-factor login is already off for {member.full_name}.", messages.WARNING)
            return redirect(back)
        if request.method == "POST":
            two_factor.turn_off(member)
            self.log_change(request, member, "Switched off two-factor login.")
            notices.two_factor_switched_off(member)
            self.message_user(request, f"Two-factor login is off for {member.full_name}. They've been emailed.")
            return redirect(back)
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "original": member,
            "title": "Switch off two-factor login?",
            "back": back,
        }
        return TemplateResponse(request, "admin/members/member/two_factor_off.html", context)

    def key_review(self, request):
        """Members without a key, with their attendance and the checks a key needs (05 §5.10, 06 §6.10)."""
        from apps.access import attendance
        from apps.site_settings.models import SiteSettings

        if not self.has_change_permission(request):
            raise PermissionDenied
        from apps.vouching import vouching

        candidates = attendance.review_list()
        reached_only = request.GET.get("reached") == "1"
        if reached_only:
            reached = vouching.reached_threshold()
            candidates = [candidate for candidate in candidates if candidate.member.pk in reached]
        summaries = vouching.summaries([candidate.member.pk for candidate in candidates])
        for candidate in candidates:
            candidate.vouches = summaries[candidate.member.pk]
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Trust and key review",
            "candidates": candidates,
            "reached_only": reached_only,
            "config": SiteSettings.load(),
        }
        return TemplateResponse(request, "admin/members/member/key_review.html", context)

    def get_inlines(self, request, obj):
        return [*super().get_inlines(request, obj), *([MemberChangeInline] if obj else [])]

    @admin.display(description="Email confirmed", boolean=True, ordering="email_verified_at")
    def email_confirmed(self, member):
        return member.email_verified

    def _set_email_confirmed(self, request, queryset, confirmed):
        count = 0
        for member in queryset:
            if member.email_verified == confirmed:
                continue
            before = changes.snapshot(member)
            member.email_verified_at = timezone.now() if confirmed else None
            member.save(update_fields=["email_verified_at"])
            changes.record(member, before, changed_by=request.user)
            count += 1
        return count

    @admin.action(description="Withdraw the selected members' email confirmation (no paying, sign-off or door)")
    def revoke_email_confirmation(self, request, queryset):
        count = self._set_email_confirmed(request, queryset, False)
        self.message_user(request, f"Withdrew the email confirmation of {count} member(s).")

    @admin.action(description="Reinstate the selected members' email confirmation (they've proved it another way)")
    def reinstate_email_confirmation(self, request, queryset):
        count = self._set_email_confirmed(request, queryset, True)
        self.message_user(request, f"Reinstated the email confirmation of {count} member(s).")

    def save_model(self, request, obj, form, change):
        before = changes.snapshot(Member.objects.get(pk=obj.pk)) if change else None
        new_address = change and "email" in form.changed_data
        if change and "email_confirmed" in form.changed_data:  # the admin ticked or unticked it (03 §3.1)
            obj.email_verified_at = timezone.now() if form.cleaned_data["email_confirmed"] else None
        elif new_address:
            obj.email_verified_at = None  # a different address hasn't been confirmed
        super().save_model(request, obj, form, change)
        if before is not None:
            changes.record(obj, before, changed_by=request.user)
        if change and "box_paid" in form.changed_data:  # the storage team ticked or unticked it (06 §6.2)
            self._set_box_flag(request, obj, form.cleaned_data["box_paid"], form.cleaned_data["box_reason"])
        if new_address and not obj.email_verified:
            email_confirmation.send_confirmation(obj)  # so the member can confirm the address they now have

    def _set_box_flag(self, request, member, paid, reason):
        from apps.storage import rules as storage

        try:
            if paid:
                storage.give_box_flag(member, request.user, reason=reason)
            else:
                storage.clear_box_flag(member, reason, request.user)
        except storage.LockerError as error:
            self.message_user(request, str(error), messages.ERROR)

    def save_formset(self, request, form, formset, change):
        if formset.model is not Address:
            return super().save_formset(request, form, formset, change)
        super().save_formset(request, form, formset, change)
        for address_form in formset.forms:
            address = address_form.instance
            ticked = "approved" in address_form.changed_data and address.approved
            if ticked and address.pk and address_form not in formset.deleted_forms:
                address.approve()  # deletes the out-of-date addresses
                notices.address_approved(address.member)
        for address in formset.deleted_objects:
            if not address.approved:  # deleting a waiting change declines it
                notices.address_declined(address.member)


@admin.register(MemberChange)
class MemberChangeAdmin(admin.ModelAdmin):
    """The audit log for all members. Read-only: it's written by the changes it records."""

    list_display = ("changed_at", "member", "field", "old_value", "new_value", "changed_by")
    list_filter = ("field",)
    search_fields = ("member__email", "member__given_name", "member__family_name")
    date_hierarchy = "changed_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(IdCheck)
class IdCheckAdmin(admin.ModelAdmin):
    """The record that a member's ID was checked. Made from the ID check pages, so read-only here."""

    list_display = ("checked_at", "member", "result", "documents_seen", "checked_by")
    list_filter = ("result",)
    search_fields = ("member__email", "member__given_name", "member__family_name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

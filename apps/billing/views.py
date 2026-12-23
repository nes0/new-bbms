"""The member's payment pages (spec 03 §3.1, §3.7-3.8) and the fake GoCardless page used when developing."""

import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from apps.core import fakes
from apps.members.decorators import email_confirmed_required
from apps.members.models import Member
from apps.payments.credit import credit_pence
from apps.payments.services import InsufficientCredit

from . import billing, gocardless, membership
from .models import Charge, MandateSetup
from .webhooks import finish_setup

logger = logging.getLogger(__name__)

SETUP_SESSION_KEY = "billing_request_id"
# Members switch between any of these themselves, any to any (decided 2026-12-22, 03 §3.7). Switching to Direct
# Debit needs a mandate, and to PayPal a subscription started at PayPal (`paypal_start`).
SWITCHABLE = (
    Member.PaymentMethod.DIRECT_DEBIT,
    Member.PaymentMethod.CREDIT,
    Member.PaymentMethod.PAYPAL,
    Member.PaymentMethod.STANDING_ORDER,
    Member.PaymentMethod.CASH,
)
CHOSEN_HERE = (Member.PaymentMethod.DIRECT_DEBIT, Member.PaymentMethod.CREDIT, *SWITCHABLE[3:])
# Paying from credit as the monthly method is offered to members without one (03 §3.1).
CREDIT_SETUP_STATUSES = (Member.Status.SETTING_UP, Member.Status.LEAVING)


def can_set_up_credit(member):
    return not member.payment_method and member.status in CREDIT_SETUP_STATUSES


def can_set_up_direct_debit(member):
    return member.status != Member.Status.LEFT and not member.banned


def can_set_up_paypal(member):
    """A PayPal subscription for someone joining (or leaving and staying after all), for anyone switching to PayPal
    (decided 2026-12-22), or a new one for a PayPal payer whose monthly amount has changed (03 §3.7, 04 §4.4)."""
    from apps.payments import paypal

    if not paypal.available() or member.banned or member.status == Member.Status.LEFT:
        return False
    return member.payment_method in SWITCHABLE or member.status in CREDIT_SETUP_STATUSES


def _discord_first(request):
    """Joining members link Discord before they can set up a payment, so before they're active (06 §6.14)."""
    from apps.discord.linking import blocks_setup

    if blocks_setup(request.user):
        messages.error(request, "First, link your Discord account: every member joins our Discord server.")
        return redirect("discord:page")
    return None


@login_required
def payment(request):
    from apps.discord.linking import blocks_setup

    member = request.user
    charges = member.charges.select_related("rental__locker").order_by("-charge_date", "-pk")[:24]
    context = {
        "member": member,
        "credit_pence": credit_pence(member),
        "charges": charges,
        "unpaid": [c for c in charges if c.status in Charge.UNPAID],
        "can_set_up_credit": can_set_up_credit(member),
        "can_set_up_direct_debit": can_set_up_direct_debit(member),
        "can_set_up_paypal": can_set_up_paypal(member),
        "discord_first": blocks_setup(member),
        "can_switch": member.payment_method in SWITCHABLE and member.status != Member.Status.LEFT,
        "bank": _bank_details(member),
    }
    return render(request, "billing/payment.html", context)


@login_required
@require_POST
@email_confirmed_required
def direct_debit_start(request):
    if (response := _discord_first(request)) is not None:
        return response
    member = request.user
    if not can_set_up_direct_debit(member):
        messages.error(request, "Rejoin first, then set up your Direct Debit.")
        return redirect("billing:payment")
    try:
        request_id, url = gocardless.client().start_mandate_setup(
            member,
            redirect_uri=request.build_absolute_uri(reverse("billing:direct-debit-done")),
            exit_uri=request.build_absolute_uri(reverse("billing:payment")),
        )
    except gocardless.GoCardlessError:
        messages.error(request, "We couldn't reach GoCardless just now. Please try again in a few minutes.")
        return redirect("billing:payment")
    MandateSetup.objects.create(member=member, billing_request_id=request_id)
    request.session[SETUP_SESSION_KEY] = request_id
    return redirect(url)


@login_required
def direct_debit_done(request):
    """GoCardless sends the member back here once they've authorised the Direct Debit."""
    request_id = request.session.pop(SETUP_SESSION_KEY, None)
    setup = MandateSetup.objects.filter(member=request.user, billing_request_id=request_id).first()
    if setup is None:
        setup = MandateSetup.objects.filter(member=request.user, completed_at__isnull=True).first()
    if setup is None:
        return redirect("billing:payment")
    try:
        done = finish_setup(setup)
    except gocardless.GoCardlessError:
        done = False
    if done:
        messages.success(request, "Your Direct Debit is set up. Thank you!")
        return redirect("members:account")
    # GoCardless also tells BBMS by webhook, so this sorts itself out shortly.
    messages.info(request, "GoCardless hasn't confirmed your Direct Debit yet. It can take a minute; check back soon.")
    return redirect("billing:payment")


@login_required
@require_POST
@email_confirmed_required
def paypal_start(request):
    """Send the member to PayPal to subscribe for their monthly amount (04 §4.4)."""
    if (response := _discord_first(request)) is not None:
        return response
    from apps.payments import paypal
    from apps.payments.views import paypal_urls

    member = request.user
    if not can_set_up_paypal(member):
        messages.error(request, "PayPal isn't available for your account. Please ask a trustee.")
        return redirect("billing:payment")
    if not member.monthly_subscription_pence:
        messages.error(request, "Choose your monthly amount first.")
        return redirect("members:change-subscription")
    return redirect(
        paypal.subscribe_url(member, member.monthly_subscription_pence, **paypal_urls(request, "subscription"))
    )


@login_required
@require_POST
@email_confirmed_required
def credit_start(request):
    """Pay the subscription from member credit (03 §3.1). A joining member needs the first month's subscription in
    their credit already: it's taken at once and they're active, never before the money is there (decided 2026-12-23).
    """
    if (response := _discord_first(request)) is not None:
        return response
    member = request.user
    if not can_set_up_credit(member):
        messages.error(request, "Paying from credit isn't available for your account. Please ask a trustee.")
        return redirect("billing:payment")
    joining = member.status == Member.Status.SETTING_UP
    if joining and not member.monthly_subscription_pence:
        messages.error(request, "Choose your monthly amount first.")
        return redirect("members:change-subscription")
    today = timezone.localdate()
    with transaction.atomic():
        member = Member.objects.select_for_update().get(pk=member.pk)
        if joining and credit_pence(member) < member.monthly_subscription_pence:
            short = member.monthly_subscription_pence - credit_pence(member)
            messages.error(
                request,
                f"Your first month (£{member.monthly_subscription_pence / 100:.2f}) is taken from your credit at once, "
                f"so top up at least £{short / 100:.2f} first.",
            )
            return redirect("billing:payment")
        member.payment_method = Member.PaymentMethod.CREDIT
        member.payment_day = membership.payment_day_for(today)
        member.save(update_fields=["payment_method", "payment_day"])
        membership.activate(member, today)
        billing.settle_from_credit(member, today, tell=False)  # the first month, now
    messages.success(
        request,
        "You'll pay from your credit. Your subscription is taken from it on the "
        f"{member.payment_day}{_ordinal(member.payment_day)} of each month: keep it topped up.",
    )
    return redirect("members:account")


@login_required
@require_POST
@email_confirmed_required
def change_method(request):
    """Any method to any method (decided 2026-12-22, 03 §3.7); to PayPal by subscribing (`paypal_start`). A Direct Debit
    mandate is kept when they switch away from it: a credit payer's backup, otherwise unused until they switch back.
    BBMS can't cancel a PayPal subscription or a standing order, so the member is asked to."""
    member = request.user
    wanted = request.POST.get("method")
    was = member.payment_method
    if was not in SWITCHABLE or member.status == Member.Status.LEFT or member.banned:
        messages.error(request, "Please ask a trustee to change how you pay.")
    elif wanted not in CHOSEN_HERE or wanted == was:
        messages.error(request, "Please choose another way to pay.")
    elif wanted == Member.PaymentMethod.DIRECT_DEBIT and not member.mandate_id:
        messages.error(request, "Set up a Direct Debit first.")
    else:
        member.payment_method = wanted
        member.save(update_fields=["payment_method"])
        messages.success(request, f"You now pay by {Member.PaymentMethod(wanted).label.lower()}.")
        if wanted == Member.PaymentMethod.STANDING_ORDER:
            messages.info(request, _standing_order_instructions(member))
        elif wanted == Member.PaymentMethod.CASH:
            messages.info(
                request,
                "Pay in cash to a trustee: they add it to your credit, and your subscription (and any locker rent) "
                "is paid from your credit on your payment day.",
            )
        if was == Member.PaymentMethod.PAYPAL:
            messages.warning(
                request,
                "Now cancel your PayPal subscription in your PayPal account. Until you do, PayPal keeps taking "
                "payments (they go into your credit).",
            )
        elif was == Member.PaymentMethod.STANDING_ORDER:
            messages.warning(
                request,
                "Now cancel your standing order with your bank. Until you do, its payments go into your credit.",
            )
    return redirect("billing:payment")


def _bank_details(member) -> dict:
    from apps.site_settings.models import SiteSettings

    config = SiteSettings.load()
    return {
        "name": config.bank_account_name,
        "sort_code": config.bank_sort_code,
        "account": config.bank_account_number,
        "reference": f"{member.given_name[:1]} {member.family_name}".strip().upper(),
        "amount": member.monthly_subscription_pence or 0,
    }


def _standing_order_instructions(member) -> str:
    bank = _bank_details(member)
    if not (bank["sort_code"] and bank["account"]):
        return "Ask a trustee for the space's bank details, then set up the standing order with your bank."
    return (
        f"Set up a monthly standing order with your bank to {bank['name'] or 'the space'}, sort code "
        f"{bank['sort_code']}, account {bank['account']}, reference {bank['reference']}, for £"
        f"{bank['amount'] / 100:.2f} (plus any locker rent). It goes into your credit when the treasurer records "
        "the bank statement, and your subscription is paid from your credit."
    )


@login_required
@require_POST
@email_confirmed_required
def pay_charge(request, charge_id):
    charge = get_object_or_404(Charge, pk=charge_id, member=request.user)
    try:
        billing.pay_charge_from_credit(charge, timezone.localdate())
    except InsufficientCredit as error:
        messages.error(request, f"{error} Top up your credit first.")
    except ValueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Paid from your credit. Thank you!")
    return redirect("billing:payment")


@login_required
@require_POST
@email_confirmed_required
def rejoin(request):
    member = membership.rejoin(request.user)
    if member.status == Member.Status.SETTING_UP:
        messages.success(request, "Welcome back! Set up your monthly payment to become active again.")
    return redirect("members:account")


def _ordinal(day):
    return "th" if 10 <= day % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")


# --- the fake GoCardless page (local development only) ---


@require_http_methods(["GET", "POST"])
def fake_gocardless(request, request_id):
    """Stands in for GoCardless's hosted page when there's no access token. DEBUG only."""
    if not fakes.allowed() or settings.GOCARDLESS_ACCESS_TOKEN:
        raise Http404
    fake = gocardless.fake()
    if request_id not in fake.billing_requests:
        raise Http404
    if request.method == "POST":
        return redirect(fake.authorise(request_id))
    return render(
        request, "billing/fake_gocardless.html", {"request_id": request_id, **fake.billing_requests[request_id]}
    )


@require_http_methods(["GET", "POST"])
def fake_gocardless_payments(request):
    """Play GoCardless when developing: send "confirmed", "failed" and other events for the fake's payments."""
    if not fakes.allowed() or settings.GOCARDLESS_ACCESS_TOKEN:
        raise Http404
    from .webhooks import process_pending, store_events

    fake = gocardless.fake()
    if request.method == "POST":
        payment_id, action = request.POST.get("payment"), request.POST.get("action")
        details = {"cause": request.POST.get("cause", "")} if action == "failed" else {}
        if payment_id in fake.payments and action in ("submitted", "confirmed", "failed", "cancelled"):
            fake.set_status(payment_id, action)
            event_id = f"EVFAKE{timezone.now().timestamp():.6f}".replace(".", "")
            store_events(
                [
                    {
                        "id": event_id,
                        "created_at": timezone.now().isoformat(),
                        "resource_type": "payments",
                        "action": action,
                        "links": {"payment": payment_id},
                        "details": details,
                    }
                ]
            )
            process_pending()
            messages.success(request, f"Sent payments.{action} for {payment_id}.")
        return redirect("billing:fake-gocardless-payments")
    return render(request, "billing/fake_gocardless_payments.html", {"payments": fake.payments})

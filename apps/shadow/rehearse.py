"""
The payment providers' webhooks on the shadow site (spec 08 §8.3, layer 4).

The live server copies GoCardless's webhooks and PayPal's notifications to the shadow site, as it does the devices'
requests. The shadow handles each one as the new system would, but as a dry run, like its billing jobs: nothing is
kept, sent or charged. Just before the rollback it notes what would have changed (`Capture`) and what each event
was, so the morning's comparison can set them against what legacy did with the same events.

Elsewhere `rehearse` just runs the block.
"""

from contextlib import contextmanager

from django.conf import settings
from django.utils import timezone


@contextmanager
def rehearse(job):
    """On the shadow site, run the block as a dry run and keep a note of what it would have done. The block gets a
    list to which it adds a description of each event it handled (None on other sites)."""
    if not settings.SHADOW_SITE:
        yield None
        return
    from apps.billing.jobs import dry_run

    from .capture import Capture
    from .models import ShadowJobRun

    events = []
    with dry_run(True):
        capture = Capture()
        yield events
        effects = capture.collect()  # before the dry run's changes are rolled back
    effects["events"] = events
    summary = ", ".join(f"{e['event']}: {e['outcome']}" for e in events) or "no events"
    ShadowJobRun.objects.create(
        job=job, run_for=timezone.localdate(), ran_at=timezone.now(), summary=summary[:500], effects=effects
    )


def _legacy_id(member):
    return member.legacy_id if member is not None and member.legacy_id is not None else None


def gocardless_events(event_ids):
    """What became of each GoCardless event, with the member it's about (by legacy id) where BBMS knows them."""
    from apps.billing.models import GoCardlessEvent
    from apps.members.models import Member
    from apps.payments.models import Payment

    described = []
    for event in GoCardlessEvent.objects.filter(event_id__in=event_ids).order_by("created_at", "pk"):
        member = None
        if event.resource_type == "payments":
            payment = Payment.objects.filter(source_id=event.resource_id).select_related("member").first()
            member = payment.member if payment else None
        elif event.resource_type == "mandates":
            member = Member.objects.filter(mandate_id=event.resource_id).first()
        described.append(
            {
                "event": f"{event.resource_type} {event.action}",
                "id": event.event_id,
                "resource": event.resource_id,
                "member": _legacy_id(member),
                "outcome": f"failed: {event.error}" if event.error else (event.outcome or "not handled"),
                "handled": bool(event.processed_at) and not event.outcome.startswith(UNKNOWN),
            }
        )
    return described


def paypal_notification(notification):
    from apps.payments import paypal_ipn

    if notification is None:
        return []
    notification.refresh_from_db()
    member = paypal_ipn.find_member(notification.data)
    kind = " ".join(filter(None, (notification.txn_type, notification.payment_status))) or "notification"
    return [
        {
            "event": f"paypal {kind}",
            "id": notification.txn_id or notification.subscr_id,
            "resource": notification.subscr_id,
            "member": _legacy_id(member),
            "outcome": f"failed: {notification.error}"
            if notification.error
            else (notification.outcome or "not handled"),
            "handled": bool(notification.processed_at),
        }
    ]


# What the GoCardless handler says about an event for something BBMS doesn't know (an old-style subscription's
# payment, say): a difference from legacy worth listing.
UNKNOWN = (
    "not a payment BBMS knows",
    "an old-style subscription's payment",
    "no member has this mandate",
    "not a set-up BBMS started",
)

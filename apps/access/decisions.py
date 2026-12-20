"""
Who gets in: fob lookup and door/exit decisions (spec 05 §5.1–5.2).

Kept separate from the web views so the same rules serve the v1 API (today's firmware), the v2 API and the tests.
"""

from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from . import tags
from .models import AccessEvent, Device, KeyFob

# A device-reported time this far in the past marks an event as delayed (05 §5.4).
DELAYED_AFTER = timedelta(minutes=1)
# Repeated taps of the same fob on the same reader within this time are recorded once. Today's door firmware
# sends up to 13 lookups per tap for a fob it hasn't cached, and with card-number matching they all match.
REPEAT_WINDOW = timedelta(seconds=10)


def find_fob(raw_tag: str) -> KeyFob | None:
    """Find an active fob from what a reader sent (05 §5.1).

    1. the full tag, exactly;
    2. for a valid 12-hex tag, its card number (fobs enrolled from a decimal-only reader have no full tag,
       and today's door firmware guesses the vendor prefix);
    3. the legacy "BB" + first 10 characters rule, for very old fob records.
    No partial matching.
    """
    tag = tags.normalise(raw_tag)
    if not tag:
        return None
    active = KeyFob.objects.filter(active=True).select_related("member")

    fob = active.filter(tag_id=tag).first()
    if fob:
        return fob
    card = tags.card_number(tag)
    if card is not None:
        fob = active.filter(card_number=card).first()
        if fob:
            return fob
    return active.filter(tag_id=("BB" + tag)[:12]).first()


def find_fob_by_card(card: str):
    """Find a fob from the `card` a v2 device sends (spec 09 §9.3). Returns (fob, reason).

    `card` is the decimal card number (1-10 digits) or the full 12-hex tag. No "BB" rule and no prefix guessing.
    Raises ValueError for anything else (the API turns that into 400 bad_card).
    """
    card = tags.normalise(str(card))
    if len(card) == 12 and all(c in "0123456789ABCDEF" for c in card):
        match = Q(tag_id=card)
        number = tags.card_number(card)
        if number is not None:
            match |= Q(card_number=number)
    elif card.isascii() and card.isdigit() and 1 <= len(card) <= 10:
        match = Q(card_number=int(card))
    else:
        raise ValueError("bad_card")
    fobs = KeyFob.objects.filter(match).select_related("member")
    fob = fobs.filter(active=True).first()
    if fob:
        return fob, ""
    lost = fobs.filter(active=False, lost_at__isnull=False).exists()
    return None, "fob_lost" if lost else "unknown_fob"


class Outcome:
    """What happened at a door or exit reader."""

    OPEN = "open"  # keyholder: open the door
    CHECKED_IN = "checked_in"  # current member who isn't a keyholder: visit recorded, door stays shut
    CHECKED_OUT = "checked_out"  # exit reader
    REFUSED = "refused"


@dataclass
class Decision:
    outcome: str
    reason: str = ""
    fob: KeyFob | None = None
    fire_check: str = ""  # what a tap out did to a fire watch (05 §5.11): "recorded", "left_empty" or ""

    @property
    def member(self):
        return self.fob.member if self.fob else None

    @property
    def allowed(self):
        return self.outcome in (Outcome.OPEN, Outcome.CHECKED_OUT)


def door_refusal_reason(member) -> str:
    """Why this member's fob doesn't open the front door, or "" if it does (05 §5.2)."""
    if not member.has_space_access:
        return "not_member"
    if not (member.trusted and member.key_holder):
        return "not_keyholder"
    if not member.email_verified:
        return "email_not_confirmed"  # 24-hour access needs a confirmed email address (03 §3.1)
    if not member.induction_confirmed:
        return "no_induction"  # 24-hour access needs a confirmed general induction (05 §5.9)
    from apps.members import induction_course

    if induction_course.needs_course(member):
        return induction_course.REASON  # the online general induction course, after any grace period (05 §5.9)
    if not (member.photo_approved or member.photo_on_wall):
        return "no_photo"
    return ""


def decide(device: Device, raw_tag: str, occurred_at=None, *, fob: KeyFob | None = None) -> Decision:
    """Decide what a tap at an entry or exit reader means, and record it.

    v2 resolves the card itself and passes the `fob` in; v1 passes the raw tag.
    """
    now = timezone.now()
    # Trust the device's time only if it's in the past (a fast device clock mustn't create future events).
    when = min(occurred_at, now) if occurred_at else now
    delayed = (now - when) > DELAYED_AFTER

    fob = fob or find_fob(raw_tag)
    if fob is None:
        # Unknown fob. Not logged: today's door firmware sends up to 13 guesses per tap for an unknown fob.
        from .fobs import capture_v1_tag

        if raw_tag and capture_v1_tag(device, raw_tag):
            return Decision(Outcome.REFUSED, "enrolled")  # captured for a member (05 §5.1); confirmed in the admin
        return Decision(Outcome.REFUSED, "unknown_fob")

    member = fob.member
    if device.role == Device.Role.EXIT:
        if not member.has_space_access:
            decision = Decision(Outcome.REFUSED, "not_member", fob)
        else:
            decision = Decision(Outcome.CHECKED_OUT, "", fob)
    else:
        reason = door_refusal_reason(member)
        if not reason:
            decision = Decision(Outcome.OPEN, "", fob)
        elif member.has_space_access:
            # A current member who just can't open the door: their tap counts as a visit (decided 2026-11-07).
            decision = Decision(Outcome.CHECKED_IN, reason, fob)
        else:
            decision = Decision(Outcome.REFUSED, reason, fob)

    kind = {
        Outcome.OPEN: AccessEvent.Kind.ENTRY,
        Outcome.CHECKED_IN: AccessEvent.Kind.CHECK_IN,
        Outcome.CHECKED_OUT: AccessEvent.Kind.EXIT,
        Outcome.REFUSED: AccessEvent.Kind.REFUSED,
    }[decision.outcome]
    already_recorded = AccessEvent.objects.filter(
        fob=fob, device=device, kind=kind, received_at__gte=now - REPEAT_WINDOW
    ).exists()
    if already_recorded:
        return decision
    AccessEvent.objects.create(
        kind=kind,
        member=member,
        fob=fob,
        device=device,
        reason=decision.reason,
        occurred_at=when,
        received_at=now,
        delayed=delayed,
    )
    if decision.outcome == Outcome.CHECKED_OUT and not delayed:
        from apps.firewatch.rules import after_exit_tap

        decision.fire_check = after_exit_tap(member, now)
    return decision

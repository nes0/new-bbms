"""
The daily comparison of the shadow site with the live (legacy) site (spec 08 §8.3, "The daily comparison report").

Made by `refresh_shadow` each morning, at the one moment both sides are at hand: the shadow's own records of the past
day (its answers to the mirrored device requests, and what its dry-run billing jobs would have done) are still there,
and the fresh copy of the live data shows what legacy actually did. Members are named by their legacy id.

Sections: door and machine decisions; subscription payments; members' status, paid-until date and payment method;
credit; GoCardless's and PayPal's events. Every difference is listed, so it can be fixed or explained. The payments
and members sections include what the copied webhooks would have changed (apps/shadow/rehearse.py).
"""

import json
from collections import Counter, defaultdict
from datetime import date, timedelta

from django.db.models import Count

from apps.shadow.capture import MEMBER_FIELDS, member_key

MAX_ROWS = 300  # rows listed per section (the counts are always complete)
MATCH_WITHIN = timedelta(seconds=90)  # a legacy log entry and a mirrored request this close are the same tap


def member_snapshot():
    """{legacy id: {status, subscription_expires, payment_method}} of the copy about to be replaced."""
    from apps.members.models import Member

    return {
        member_key(row["legacy_id"], row["pk"]): {f: _plain(row[f]) for f in MEMBER_FIELDS}
        for row in Member.objects.values("pk", "legacy_id", *MEMBER_FIELDS)
    }


def snapshot_to_json(snapshot):
    return {str(key): fields for key, fields in snapshot.items()}


def snapshot_from_json(data):
    """JSON keys are strings: legacy ids back to numbers, as `member_key` makes them."""
    return {int(key) if key.isdigit() else key: fields for key, fields in data.items()}


def _plain(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def _section(title, matched, rows, notes=(), differences=None):
    """Rows with an "explained" note (a change made in legacy during the day, say) are listed but not counted as
    differences: `explained` counts them."""
    explained = sum(1 for row in rows if row.get("explained"))
    rows = sorted(rows, key=lambda row: bool(row.get("explained")))  # the unexplained first (a stable sort)
    return {
        "title": title,
        "matched": matched,
        "differences": len(rows) - explained if differences is None else differences,
        "explained": explained,
        "rows": rows[:MAX_ROWS],
        "notes": list(notes),
    }


def _status_changed(who, before, after):
    """Why a member's taps may differ: legacy changed their membership during the day (the shadow's copy is from the
    morning before)."""
    old, new = (before or {}).get(who), (after or {}).get(who)
    if old and new and old["status"] != new["status"]:
        return f"membership changed in legacy during the day ({old['status']} → {new['status']})"
    return ""


# -- Doors and machines -----------------------------------------------------------------------------------------------


def _shadow_answer(request):
    if 200 <= request.status < 300:  # the door API opens with a 201
        return "allowed", ""
    try:
        body = json.loads(request.response_body or "{}")
        reason = body.get("error") or body.get("reason") or "" if isinstance(body, dict) else ""
    except ValueError:
        reason = request.response_body[:80]
    return "refused", f"{request.status} {reason}".strip()


def _legacy_answer(event):
    from apps.access.models import AccessEvent

    if event.kind == AccessEvent.Kind.ENTRY:
        return "allowed", ""
    if event.kind == AccessEvent.Kind.CHECK_IN:
        return "refused", "402 not a keyholder"
    return "refused", event.reason.replace("legacy_", "")


def doors(mirrored, since, until, before=None, after=None):
    """Every tap in legacy's log in the window, set against the shadow's answer to the same request. A difference
    that comes from a change made in legacy during the day (a fob issued, a membership changed) is explained."""
    from apps.access.decisions import REPEAT_WINDOW, find_fob
    from apps.access.models import AccessEvent

    fobs = {}  # fob id: (member's key, issued during the day)

    def explain(fob, who):
        if fob is not None and fob.issued_at is not None and fob.issued_at >= since:
            return "fob issued in legacy during the day"
        return _status_changed(who, before, after)

    shadow = []  # (request, fob id or None)
    unknown = 0
    for request in mirrored:
        if not (request.mirrored and request.method == "POST" and request.path.split("?")[0] == "/acs/activity"):
            continue
        try:
            fob = find_fob(request.tag) if request.tag else None
        except ValueError:
            fob = None
        if fob is None and request.status == 404:
            unknown += 1  # an unknown fob (the door tries up to 13 guesses each tap): legacy doesn't log these
            continue
        if fob is not None:
            fobs[fob.pk] = fob
        shadow.append([request, fob.pk if fob else None, False])
    shadow.sort(key=lambda item: item[0].received_at)  # legacy's entries take the earliest copies of each tap

    events = (
        AccessEvent.objects.filter(occurred_at__gte=since, occurred_at__lte=until, device__isnull=False)
        .exclude(kind=AccessEvent.Kind.EXIT)
        .select_related("device", "fob", "member")
        .order_by("occurred_at")
    )
    rows, agree, legacy_only = [], 0, 0
    for event in events:
        match = next(
            (
                item
                for item in shadow
                if not item[2]
                and item[0].device_id == event.device.device_id
                and item[1] is not None
                and item[1] == event.fob_id
                and abs(item[0].received_at - event.occurred_at) <= MATCH_WITHIN
            ),
            None,
        )
        legacy = _legacy_answer(event)
        member = event.member.legacy_id if event.member else None
        if match is None:
            legacy_only += 1
            rows.append(
                {
                    "when": _plain(event.occurred_at),
                    "device": event.device.device_id,
                    "member": member,
                    "legacy": " ".join(filter(None, legacy)),
                    "shadow": "(no copy of this request)",
                    "explained": "",
                }
            )
            continue
        match[2] = True
        answer = _shadow_answer(match[0])
        if answer[0] == legacy[0]:
            agree += 1
            continue
        rows.append(
            {
                "when": _plain(event.occurred_at),
                "device": event.device.device_id,
                "member": member,
                "legacy": " ".join(filter(None, legacy)),
                "shadow": " ".join(filter(None, answer)),
                "explained": explain(event.fob, member),
            }
        )
    # The door sends up to 13 guesses per tap, and a fob held at the reader is read again every second: copies of the
    # same fob at the same device close together are one tap, as in the shadow's own log.
    copies = defaultdict(list)
    for request, fob, _ in shadow:
        if fob is not None:
            copies[(request.device_id, fob)].append(request.received_at)
    shadow_only, repeats = [], 0
    for request, fob, matched in shadow:
        if matched or not since <= request.received_at <= until:
            continue
        if any(
            timedelta(0) < request.received_at - t <= REPEAT_WINDOW for t in copies.get((request.device_id, fob), ())
        ):
            repeats += 1
            continue
        shadow_only.append((request, fobs.get(fob)))
    for request, fob in shadow_only:
        member = fob.member.legacy_id if fob is not None else None
        rows.append(
            {
                "when": _plain(request.received_at),
                "device": request.device_id,
                "member": member,
                "legacy": "(not in legacy's log)",
                "shadow": " ".join(filter(None, _shadow_answer(request))),
                "explained": explain(fob, member),
            }
        )
    notes = [
        f"{legacy_only} tap(s) in legacy's log with no copy at the shadow (mirror off, or the shadow didn't answer)",
        f"{len(shadow_only)} copied tap(s) not in legacy's log",
        f"{repeats} repeat copies of a tap left out (the same fob at the same reader within "
        f"{REPEAT_WINDOW.seconds} seconds)",
        f"{unknown} copied request(s) for unknown fobs left out (legacy doesn't log them)",
    ]
    return _section("Door and machine decisions", agree, rows, notes)


# -- Billing ----------------------------------------------------------------------------------------------------------


# Known differences between legacy and the new system, labelled in the report rather than counted (see each section).
OLD_STYLE = "an old-style GoCardless subscription: legacy's to run until cutover; the shadow ignores it (08 §8.2)"
RETRY = "legacy's weekly retry of an unpaid month: the new system stops after its own retries (03 §3.6)"
KEPT_ACTIVE = (
    "legacy keeps a member active while it retries each week (a legacy bug); the new system suspends (03 §3.5)"
)
FROM_CREDIT = "a PayPal payer's month taken from their credit: legacy waits for PayPal (03 §3.6)"
SUSPENSION = "legacy ends a suspension the next night; here it lasts {days} days (03 §3.6)"
LEAVING = "legacy lets a leaving member go on their paid-until day; the new system the day after (03 §3.8)"
MOVED_BACK = (
    "legacy moves paid-until back as soon as a Direct Debit fails; the new system once its own retries have failed "
    "(03 §3.6)"
)
REFUSED = (
    "legacy recorded no Direct Debit and left the charge due: GoCardless probably refused it (a mandate no longer "
    "usable); the shadow sends nothing, so it can't tell (03 §3.6)"
)
JOINED = "joined in legacy during the day: the shadow's copy is from the morning before"
SET_UP_ON_LEGACY = "a Direct Debit set up on legacy's pages: the shadow never sees them"


def _old_style_payers(since):
    """Members who paid by an old-style GoCardless subscription in the two months before `since`, or since."""
    from apps.payments.models import Payment

    recent = Payment.objects.filter(
        source=Payment.Source.GOCARDLESS_OLD, member__isnull=False, created_at__gte=since - timedelta(days=62)
    )
    return {member_key(legacy_id, pk) for legacy_id, pk in recent.values_list("member__legacy_id", "member_id")}


def _retried_by_legacy():
    """Members with an unpaid subscription charge legacy has tried more than once (it retries weekly, for ever)."""
    from apps.billing.models import Charge

    retried = (
        Charge.objects.filter(kind=Charge.Kind.SUBSCRIPTION)
        .exclude(status__in=(Charge.Status.PAID, Charge.Status.CANCELLED))
        .annotate(tries=Count("payments"))
        .filter(tries__gte=2)
    )
    return {member_key(legacy_id, pk) for legacy_id, pk in retried.values_list("member__legacy_id", "member_id")}


def _failed_direct_debits():
    """Members with an unpaid subscription charge whose Direct Debit has failed at least once."""
    from apps.billing.models import Charge
    from apps.payments.models import Payment

    failing = Charge.objects.filter(kind=Charge.Kind.SUBSCRIPTION, payments__status=Payment.Status.FAILED).exclude(
        status__in=(Charge.Status.PAID, Charge.Status.CANCELLED)
    )
    return {member_key(legacy_id, pk) for legacy_id, pk in failing.values_list("member__legacy_id", "member_id")}


def _refused_direct_debits(since, until):
    """Direct Debit payers with a subscription charge legacy has left due with no payment at all, dated in the period
    or before it: legacy asked GoCardless and was refused (it logs the error and records nothing), most likely because
    the mandate is no longer usable. The shadow's dry run can't know that, and takes the payment, again each night
    while the charge stays due in legacy's copy."""
    from apps.billing.models import Charge
    from apps.members.models import Member

    if since is None or until is None:
        return set()
    refused = Charge.objects.filter(
        kind=Charge.Kind.SUBSCRIPTION,
        status=Charge.Status.DUE,
        charge_date__lte=until.date(),
        payments__isnull=True,
        member__payment_method=Member.PaymentMethod.DIRECT_DEBIT,
    )
    return {member_key(legacy_id, pk) for legacy_id, pk in refused.values_list("member__legacy_id", "member_id")}


def _is_a_retry(payment):
    return payment.charge_id is not None and payment.charge.payments.filter(created_at__lt=payment.created_at).exists()


def _joined_during(since, until):
    from apps.members.models import Member

    if since is None or until is None:
        return set()
    joined = Member.objects.filter(date_joined__gte=since, date_joined__lte=until)
    return {member_key(legacy_id, pk) for legacy_id, pk in joined.values_list("legacy_id", "pk")}


def _paypal_payers():
    from apps.members.models import Member

    payers = Member.objects.filter(payment_method=Member.PaymentMethod.PAYPAL)
    return {member_key(legacy_id, pk) for legacy_id, pk in payers.values_list("legacy_id", "pk")}


def payments(runs, since, until):
    """Subscription payments: what the shadow's billing would have taken from each member, against legacy."""
    from apps.payments.models import Payment

    shadow = defaultdict(list)
    for run in runs:
        for p in run.effects.get("payments", []):
            if p.get("reason") == Payment.Reason.SUBSCRIPTION:
                shadow[p["member"]].append((p["amount_pence"], p["source"]))
    legacy, retries = defaultdict(list), defaultdict(list)
    taken = Payment.objects.filter(
        reason=Payment.Reason.SUBSCRIPTION, created_at__gte=since, created_at__lte=until, legacy_id__isnull=False
    ).select_related("member", "charge")
    for p in taken:
        who = member_key(p.member.legacy_id if p.member else None, p.member_id)
        legacy[who].append((p.amount_pence, p.source))
        retries[who].append(_is_a_retry(p))
    paypal = _paypal_payers()
    joined = _joined_during(since, until)
    refused = _refused_direct_debits(since, until)

    def explain(who, mine, theirs):
        if not mine and who in joined:
            return JOINED
        if mine:
            from_credit = not theirs and all(s == Payment.Source.BALANCE for _, s in mine) and who in paypal
            if not theirs and who in refused and all(s == Payment.Source.GOCARDLESS for _, s in mine):
                return REFUSED
            return FROM_CREDIT if from_credit else ""
        if all(s == Payment.Source.GOCARDLESS_OLD for _, s in theirs):
            return OLD_STYLE
        return RETRY if all(retries[who]) else ""

    rows, agree = [], 0
    for who in sorted(set(shadow) | set(legacy), key=str):
        mine, theirs = sorted(shadow.get(who, [])), sorted(legacy.get(who, []))
        if [a for a, _ in mine] == [a for a, _ in theirs]:
            agree += 1
            continue
        rows.append(
            {
                "member": who,
                "shadow": ", ".join(f"£{a / 100:.2f} ({s})" for a, s in mine) or "nothing",
                "legacy": ", ".join(f"£{a / 100:.2f} ({s})" for a, s in theirs) or "nothing",
                "explained": explain(who, mine, theirs),
            }
        )
    billing_runs = [run for run in runs if run.job not in WEBHOOK_JOBS]
    notes = [f"{len(billing_runs)} dry-run billing job run(s) on the shadow in this period"]
    if not billing_runs:
        notes.append("No shadow billing runs in this period: every legacy payment shows as a difference.")
    return _section("Subscription payments", agree, rows, notes)


# -- Members ----------------------------------------------------------------------------------------------------------


def _paid_out_of_sight(since, until):
    """{member's key: how} for members who paid legacy during the day in a way the shadow can't see (it gets copies of
    GoCardless's and PayPal's webhooks only): by card, cash, standing order, or as recorded by an admin."""
    from apps.payments.models import Payment

    seen_by_shadow = (Payment.Source.GOCARDLESS, Payment.Source.PAYPAL, Payment.Source.BALANCE)
    paid = {}
    for p in (
        Payment.objects.filter(created_at__gte=since, created_at__lte=until, member__isnull=False)
        .exclude(source__in=seen_by_shadow)
        .select_related("member")
    ):
        paid[member_key(p.member.legacy_id, p.member_id)] = p.get_source_display().lower()
    return paid


def members(runs, before, after=None, since=None, until=None):
    """Changes to members' status, paid-until date and payment method: the shadow's predictions against legacy's. A
    change legacy made after a payment the shadow can't see (a card payment, say) is explained, as are the known
    differences of rule (the labels above `payments`)."""
    from apps.payments.models import Payment
    from apps.site_settings.models import SiteSettings

    after = member_snapshot() if after is None else after
    out_of_sight = _paid_out_of_sight(since, until) if since and until else {}
    old_style = _old_style_payers(since) if since else set()
    retried = _retried_by_legacy()
    failed = _failed_direct_debits()
    refused = _refused_direct_debits(since, until)
    from_credit = {
        p["member"]
        for run in runs
        for p in run.effects.get("payments", [])
        if p.get("reason") == Payment.Reason.SUBSCRIPTION and p.get("source") == Payment.Source.BALANCE
    }
    paypal = _paypal_payers()
    days = SiteSettings.load().suspended_to_left_days
    predicted = {}
    for run in sorted(runs, key=lambda r: r.ran_at):
        for change in run.effects.get("members", []):
            predicted[(change["member"], change["field"])] = change["new"]
    actual = {}
    for who, old in before.items():
        new = after.get(who)
        if new is None:
            continue
        for field in MEMBER_FIELDS:
            if new[field] != old[field]:
                actual[(who, field)] = (old[field], new[field])

    def explain(who, field, shadow_new, legacy_change):
        was = before.get(who) or {}
        if who in old_style:
            return OLD_STYLE
        if legacy_change and not shadow_new and who in out_of_sight:
            return f"paid in legacy during the day ({out_of_sight[who]})"
        if shadow_new and not legacy_change and field == "subscription_expires" and who in from_credit & paypal:
            return FROM_CREDIT
        if shadow_new and not legacy_change and field == "subscription_expires" and who in refused:
            return REFUSED
        if (
            field == "subscription_expires"
            and legacy_change
            and not shadow_new
            and who in failed
            and legacy_change[0]
            and legacy_change[1]
            and str(legacy_change[1]) < str(legacy_change[0])
        ):
            return MOVED_BACK
        if field != "status":
            return ""
        if shadow_new == "suspended" and not legacy_change and who in retried:
            return KEPT_ACTIVE
        if legacy_change == ("suspended", "left") and not shadow_new:
            return SUSPENSION.format(days=days)
        if legacy_change == ("leaving", "left") and not shadow_new and since and until:
            expires = was.get("subscription_expires")
            if expires and since.date() <= date.fromisoformat(str(expires)) <= until.date():
                return LEAVING
        return ""

    rows, agree = [], 0
    for key in sorted(set(predicted) | set(actual), key=str):
        who, field = key
        shadow_new = predicted.get(key)
        legacy_change = actual.get(key)
        if legacy_change and shadow_new == legacy_change[1]:
            agree += 1
            continue
        rows.append(
            {
                "member": who,
                "field": field.replace("_", " "),
                "was": legacy_change[0] if legacy_change else (before.get(who) or {}).get(field),
                "shadow": shadow_new if key in predicted else "(no change)",
                "legacy": legacy_change[1] if legacy_change else "(no change)",
                "explained": explain(who, field, key in predicted and shadow_new, legacy_change),
            }
        )
    notes = [
        "A change made in legacy during the day (a payment, a member leaving) shows as legacy only: the shadow's copy "
        "is from the morning before.",
    ]
    return _section("Members: status, paid-until date, payment method", agree, rows, notes)


# -- Webhooks ---------------------------------------------------------------------------------------------------------

WEBHOOK_JOBS = {"gocardless_webhook": "GoCardless", "paypal_ipn": "PayPal"}


def webhook_events(runs, since=None, until=None):
    """The payment providers' events copied to the shadow (apps/shadow/rehearse.py): those it couldn't make sense of
    are listed. What the others would have changed is in the payments and members sections, with the billing jobs'.

    A payment legacy's own billing created overnight can't be known to the shadow (its copy is from the morning
    before), so its "created" event comes in unknown. The fresh copy shows whose it is: if the shadow's billing took a
    Direct Debit from the same member, it's counted as matched (the amounts are compared under subscription
    payments). One a member made on legacy's pages during the day (a credit top-up, an induction fee) is explained:
    the shadow never sees those pages."""
    from apps.payments.models import Payment

    unknown = {
        event.get("resource")
        for run in runs
        if run.job in WEBHOOK_JOBS
        for event in run.effects.get("events", [])
        if not event.get("handled")
    }
    known = {
        p.source_id: p
        for p in Payment.objects.filter(source_id__in=unknown - {None, ""}, member__isnull=False).select_related(
            "member", "charge"
        )
    }
    owners = {source_id: member_key(p.member.legacy_id, p.member_id) for source_id, p in known.items()}

    def made_on_legacys_pages(payment):
        if payment is None or since is None or until is None or payment.reason == Payment.Reason.SUBSCRIPTION:
            return ""
        if since <= payment.created_at <= until:
            return f"made in legacy during the day ({payment.get_reason_display().lower()})"
        return ""

    joined = _joined_during(since, until)

    def explain(event):
        payment = known.get(event.get("resource"))
        if event.get("outcome") == "not a set-up BBMS started":
            return SET_UP_ON_LEGACY
        if owners.get(event.get("resource")) in joined:
            return JOINED
        if "old-style" in event.get("outcome", "") or (payment and payment.source == Payment.Source.GOCARDLESS_OLD):
            return OLD_STYLE
        if payment and payment.reason == Payment.Reason.SUBSCRIPTION and _is_a_retry(payment):
            return RETRY
        return made_on_legacys_pages(payment) if event["event"] == "payments created" else ""

    billed_by_dd = {
        p["member"]
        for run in runs
        if run.job not in WEBHOOK_JOBS
        for p in run.effects.get("payments", [])
        if p.get("source") == Payment.Source.GOCARDLESS
    }

    deliveries, kinds, rows, handled, legacy_billing = Counter(), Counter(), [], 0, 0
    for run in sorted(runs, key=lambda r: r.ran_at):
        if run.job not in WEBHOOK_JOBS:
            continue
        deliveries[WEBHOOK_JOBS[run.job]] += 1
        for event in run.effects.get("events", []):
            kinds[event["event"]] += 1
            if event.get("handled"):
                handled += 1
                continue
            owner = owners.get(event.get("resource"))
            if event["event"] == "payments created" and owner is not None and owner in billed_by_dd:
                legacy_billing += 1
                continue
            rows.append(
                {
                    "when": _plain(run.ran_at),
                    "event": event["event"],
                    "member": event.get("member") if event.get("member") is not None else owner,
                    "resource": event.get("resource", ""),
                    "shadow": event.get("outcome", ""),
                    "explained": explain(event),
                }
            )
    notes = [
        "Copies received: " + (", ".join(f"{who} {n}" for who, n in sorted(deliveries.items())) or "none"),
    ]
    if kinds:
        notes.append("Events: " + ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items())))
    if legacy_billing:
        notes.append(
            f"{legacy_billing} payment(s) created by legacy's billing counted as matched: the shadow took a Direct "
            "Debit from the same member."
        )
    notes.append(
        "Listed: events the new system wouldn't act on, such as a payment of an old-style GoCardless subscription "
        "(dropped at cutover, 08 §8.2), or one it couldn't handle. The member comes from the fresh copy if the shadow "
        "didn't know the payment."
    )
    return _section("GoCardless and PayPal events", handled + legacy_billing, rows, notes)


# -- Credit -----------------------------------------------------------------------------------------------------------


def credit(differences, members_counted):
    rows = [{"member": legacy_id, "new minus legacy": f"{diff / 100:+.2f}"} for legacy_id, diff in differences]
    return _section("Credit balance against legacy's cached balance", members_counted - len(rows), rows)


# -- Device response times --------------------------------------------------------------------------------------------

SLOW_MS = 1000  # an answer slower than this is listed: the door waits for it


def response_times(mirrored, since, until):
    """How long the shadow took to answer the devices' copied requests (its own time, not the network's), by device
    and kind of request. Answers slower than SLOW_MS are listed: before the devices are switched over (08 §8.3)."""
    groups = defaultdict(list)
    rows = []
    for request in mirrored:
        if not (request.mirrored and request.path.startswith("/acs/") and since <= request.received_at <= until):
            continue
        kind = "tap" if request.path.startswith("/acs/activity") or request.path.startswith("/acs/status") else "other"
        if request.path.startswith("/acs/node/"):
            kind = request.path.split("?")[0].rsplit("/", 1)[-1]  # heartbeat, boot
        groups[(request.device_id or "(no device)", kind)].append(request.duration_ms)
        if request.duration_ms > SLOW_MS:
            rows.append(
                {
                    "when": _plain(request.received_at),
                    "device": request.device_id,
                    "request": request.path.split("?")[0],
                    "ms": request.duration_ms,
                }
            )
    notes = []
    for (device, kind), times in sorted(groups.items()):
        times.sort()
        p95 = times[min(len(times) - 1, int(len(times) * 0.95))]
        notes.append(
            f"{device} {kind}: {len(times)} answered, median {times[len(times) // 2]} ms, 95% within {p95} ms, "
            f"slowest {times[-1]} ms"
        )
    if not notes:
        notes.append("No copied device requests in this period.")
    matched = sum(len(times) for times in groups.values()) - len(rows)
    return _section(f"Device response times (over {SLOW_MS} ms listed)", matched, rows, notes)


def build(*, since, until, before, mirrored, runs, credit_differences, members_counted):
    """All the sections, and the total number of differences."""
    after = member_snapshot()
    sections = [
        doors(mirrored, since, until, before, after),
        payments(runs, since, until),
        members(runs, before, after, since, until),
        credit(credit_differences, members_counted),
        webhook_events(runs, since, until),
        response_times(mirrored, since, until),
    ]
    return sections, sum(s["differences"] for s in sections)

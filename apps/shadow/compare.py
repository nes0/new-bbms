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
from datetime import timedelta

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


def _plain(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def _section(title, matched, rows, notes=(), differences=None):
    return {
        "title": title,
        "matched": matched,
        "differences": len(rows) if differences is None else differences,
        "rows": rows[:MAX_ROWS],
        "notes": list(notes),
    }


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


def doors(mirrored, since, until):
    """Every tap in legacy's log in the window, set against the shadow's answer to the same request."""
    from apps.access.decisions import REPEAT_WINDOW, find_fob
    from apps.access.models import AccessEvent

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
        shadow_only.append(request)
    for request in shadow_only:
        rows.append(
            {
                "when": _plain(request.received_at),
                "device": request.device_id,
                "member": None,
                "legacy": "(not in legacy's log)",
                "shadow": " ".join(filter(None, _shadow_answer(request))),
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


def payments(runs, since, until):
    """Subscription payments: what the shadow's billing would have taken from each member, against legacy."""
    from apps.payments.models import Payment

    shadow = defaultdict(list)
    for run in runs:
        for p in run.effects.get("payments", []):
            if p.get("reason") == Payment.Reason.SUBSCRIPTION:
                shadow[p["member"]].append((p["amount_pence"], p["source"]))
    legacy = defaultdict(list)
    taken = Payment.objects.filter(
        reason=Payment.Reason.SUBSCRIPTION, created_at__gte=since, created_at__lte=until, legacy_id__isnull=False
    ).select_related("member")
    for p in taken:
        legacy[member_key(p.member.legacy_id if p.member else None, p.member_id)].append((p.amount_pence, p.source))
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
            }
        )
    billing_runs = [run for run in runs if run.job not in WEBHOOK_JOBS]
    notes = [f"{len(billing_runs)} dry-run billing job run(s) on the shadow in this period"]
    if not billing_runs:
        notes.append("No shadow billing runs in this period: every legacy payment shows as a difference.")
    return _section("Subscription payments", agree, rows, notes)


# -- Members ----------------------------------------------------------------------------------------------------------


def members(runs, before):
    """Changes to members' status, paid-until date and payment method: the shadow's predictions against legacy's."""
    after = member_snapshot()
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
            }
        )
    notes = [
        "A change made in legacy during the day (a payment, a member leaving) shows as legacy only: the shadow's copy "
        "is from the morning before.",
    ]
    return _section("Members: status, paid-until date, payment method", agree, rows, notes)


# -- Webhooks ---------------------------------------------------------------------------------------------------------

WEBHOOK_JOBS = {"gocardless_webhook": "GoCardless", "paypal_ipn": "PayPal"}


def webhook_events(runs):
    """The payment providers' events copied to the shadow (apps/shadow/rehearse.py): those it couldn't make sense of
    are listed. What the others would have changed is in the payments and members sections, with the billing jobs'.

    A payment legacy's own billing created overnight can't be known to the shadow (its copy is from the morning
    before), so its "created" event comes in unknown. The fresh copy shows whose it is: if the shadow's billing took a
    Direct Debit from the same member, it's counted as matched (the amounts are compared under subscription
    payments)."""
    from apps.payments.models import Payment

    unknown = {
        event.get("resource")
        for run in runs
        if run.job in WEBHOOK_JOBS
        for event in run.effects.get("events", [])
        if not event.get("handled")
    }
    owners = {
        p.source_id: member_key(p.member.legacy_id, p.member_id)
        for p in Payment.objects.filter(source_id__in=unknown - {None, ""}, member__isnull=False).select_related(
            "member"
        )
    }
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


def build(*, since, until, before, mirrored, runs, credit_differences, members_counted):
    """All the sections, and the total number of differences."""
    sections = [
        doors(mirrored, since, until),
        payments(runs, since, until),
        members(runs, before),
        credit(credit_differences, members_counted),
        webhook_events(runs),
    ]
    return sections, sum(s["differences"] for s in sections)

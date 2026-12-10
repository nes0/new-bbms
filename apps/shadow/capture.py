"""
What a billing job on the shadow site would have done (spec 08 §8.3).

The shadow's billing jobs always run as dry runs: nothing is sent, and their changes last only until the morning's
copy replaces them (so the night's jobs build on each other, as they would live). `Capture` notes their effects (the
charges and payments they created, and the changes to members' status, paid-until date and payment method), naming
members by their legacy id so the record still means something after the next nightly copy.
"""

from django.db.models import Max

MEMBER_FIELDS = ("status", "subscription_expires", "payment_method")


def member_key(legacy_id, pk):
    return legacy_id if legacy_id is not None else f"new-{pk}"


def _value(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


class Capture:
    """Start before the job runs (inside its transaction); `collect()` after it, before the rollback."""

    def __init__(self):
        from apps.billing.models import Charge
        from apps.members.models import Member
        from apps.payments.models import Payment

        self.members = {row["pk"]: row for row in Member.objects.values("pk", "legacy_id", *MEMBER_FIELDS)}
        self.last_charge = Charge.objects.aggregate(last=Max("pk"))["last"] or 0
        self.last_payment = Payment.objects.aggregate(last=Max("pk"))["last"] or 0

    def _who(self, pk):
        row = self.members.get(pk)
        return member_key(row["legacy_id"] if row else None, pk)

    def collect(self) -> dict:
        from apps.billing.models import Charge
        from apps.members.models import Member
        from apps.payments.models import Payment

        charges = [
            {
                "member": self._who(c.member_id),
                "kind": c.kind,
                "charge_date": _value(c.charge_date),
                "amount_pence": c.amount_pence,
                "status": c.status,
            }
            for c in Charge.objects.filter(pk__gt=self.last_charge).order_by("pk")
        ]
        payments = [
            {
                "member": self._who(p.member_id),
                "reason": p.reason,
                "source": p.source,
                "amount_pence": p.amount_pence,
                "status": p.status,
            }
            for p in Payment.objects.filter(pk__gt=self.last_payment).order_by("pk")
        ]
        changes = []
        for row in Member.objects.filter(pk__in=self.members).values("pk", *MEMBER_FIELDS):
            before = self.members[row["pk"]]
            for field in MEMBER_FIELDS:
                if row[field] != before[field]:
                    changes.append(
                        {
                            "member": self._who(row["pk"]),
                            "field": field,
                            "old": _value(before[field]),
                            "new": _value(row[field]),
                        }
                    )
        return {"charges": charges, "payments": payments, "members": changes}

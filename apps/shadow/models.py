"""
What the shadow site answered to the devices' requests (spec 08 §8.3, layer 4).

The live server copies every device request to the shadow site (tools/shadow/nginx-shadow-mirror.conf) and throws the
shadow's answer away. The shadow site keeps a record of each request and its answer here, so the daily comparison can
set them against what the live site decided (legacy's access log, in the next morning's copy). These rows are kept
across the nightly refresh, which replaces everything else (`refresh_shadow`).
"""

from django.db import models

KEEP_DAYS = 90  # older records are dropped at the nightly refresh


class MirroredRequest(models.Model):
    """One device request the shadow site received, and what it answered."""

    received_at = models.DateTimeField(db_index=True)
    mirrored = models.BooleanField(
        default=False, help_text="Copied by the live server's mirror (it sends the X-BBMS-Mirror header)."
    )
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=500)
    device_id = models.CharField(
        "device", max_length=100, blank=True, help_text="The device the shadow site took the request to be from."
    )
    tag = models.CharField("fob tag", max_length=50, blank=True, db_index=True)
    request_body = models.TextField(blank=True)
    status = models.PositiveSmallIntegerField("shadow's answer (HTTP status)")
    response_body = models.TextField("shadow's answer", blank=True)
    duration_ms = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-received_at"]
        verbose_name = "mirrored device request"

    def __str__(self):
        return f"{self.method} {self.path} → {self.status} ({self.received_at:%Y-%m-%d %H:%M:%S})"


class ShadowJobRun(models.Model):
    """What a billing job on the shadow site would have done (it always runs as a dry run), recorded before its changes
    are rolled back, for the comparison with what legacy actually did (08 §8.3). Members are named by their legacy id,
    which stays the same from one nightly copy to the next (the new ids don't)."""

    job = models.CharField(max_length=50)
    run_for = models.DateField(help_text="The day the job ran as.")
    ran_at = models.DateTimeField(db_index=True)
    summary = models.CharField(max_length=500, blank=True)
    # {"charges": [{member, kind, charge_date, amount_pence}], "payments": [{member, reason, source, amount_pence,
    #  status}], "members": [{member, field, old, new}]}
    effects = models.JSONField(default=dict)

    class Meta:
        ordering = ["-ran_at"]

    def __str__(self):
        return f"{self.job} for {self.run_for}"


class ComparisonReport(models.Model):
    """The daily comparison of the shadow site with the live (legacy) site, made at each nightly refresh (08 §8.3)."""

    made_at = models.DateTimeField(db_index=True)
    covers_from = models.DateTimeField(null=True, blank=True)
    covers_to = models.DateTimeField()
    dump = models.CharField(max_length=200, blank=True)
    differences = models.PositiveIntegerField(default=0)
    # [{"title", "matched", "differences": int, "rows": [{...}], "notes": [str]}]
    sections = models.JSONField(default=list)
    # The members of the copy this report was made from ({legacy id: {field: value}}), as the next morning's "before":
    # by then the shadow's own jobs have changed its data. Kept on the newest report only.
    baseline = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-made_at"]

    def __str__(self):
        return f"Comparison of {self.made_at:%Y-%m-%d}: {self.differences} difference(s)"


# Kept through the nightly refresh, which replaces everything else (refresh_shadow).
KEPT_MODELS = (MirroredRequest, ShadowJobRun, ComparisonReport)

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

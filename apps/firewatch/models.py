"""The fire watch after hot work (spec 05 §5.11): what the fire-watch node measures, and each watch."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class HotWorkSource(models.Model):
    """A current clamp (on a welder) or a flame sensor wired to the fire-watch node. The node is told the thresholds
    when it checks in, and names the source when it reports hot work."""

    device = models.ForeignKey(
        "access.Device",
        on_delete=models.CASCADE,
        related_name="hot_work_sources",
        limit_choices_to={"role": "fire_watch"},
    )
    source = models.SlugField(max_length=30, help_text='What the node calls it, e.g. "welder-1".')
    name = models.CharField(max_length=60, help_text='What people call it, e.g. "MIG welder".')
    current_threshold_amps = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Hot work while the current is above this. Leave blank for a flame sensor.",
    )

    class Meta:
        ordering = ["device", "source"]
        constraints = [models.UniqueConstraint(fields=["device", "source"], name="one_hot_work_source_per_name")]

    def __str__(self):
        return f"{self.name} ({self.source})"


class FireWatch(models.Model):
    """One watch: from the first hot work until someone checks for fire, or it's given up on."""

    class Ending(models.TextChoices):
        FOB = "fob", "Checked (fob tap)"
        WEBSITE = "website", "Checked on the website"
        EXIT = "exit", "Assumed (exit tap)"
        TIMED_OUT = "timed_out", "Not confirmed (timed out)"

    device = models.ForeignKey(
        "access.Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="fire_watches"
    )
    started_at = models.DateTimeField(help_text="The first hot work of this watch.")
    sources = models.JSONField(default=list, blank=True, help_text="Everything that reported hot work, in order.")
    active_sources = models.JSONField(
        default=list, blank=True, help_text="Sources whose current (or flame) is on now: hot work in progress."
    )
    hot_work_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Who tapped in on the fire-watch node as doing the hot work (optional).",
    )
    hot_work_ended_at = models.DateTimeField(null=True, blank=True, help_text="The latest end of hot work.")
    check_due_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_how = models.CharField(max_length=20, choices=Ending.choices, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    left_empty_at = models.DateTimeField(
        null=True, blank=True, help_text="A breach: the last person tapped out before the check was due."
    )
    left_empty_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-started_at"]
        verbose_name = "fire watch"

    def __str__(self):
        return f"Fire watch from {timezone.localtime(self.started_at):%-d %b %Y %H:%M}"


class HotWorkEvent(models.Model):
    """What the fire-watch node reported, kept so a disputed watch can be pieced together."""

    class Event(models.TextChoices):
        STARTED = "started", "Started (current or flame on)"
        ENDED = "ended", "Ended (current or flame off)"
        BUTTON = "button", "Hot work button pressed"

    watch = models.ForeignKey(FireWatch, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    device = models.ForeignKey("access.Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    event = models.CharField(max_length=10, choices=Event.choices)
    source = models.CharField(max_length=30)
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["occurred_at", "pk"]
        constraints = [
            # A resent report (after a lost reply, or from the node's offline queue) is recorded once.
            models.UniqueConstraint(
                fields=["device", "event", "source", "occurred_at"], name="one_hot_work_event_per_moment"
            )
        ]

    def __str__(self):
        return f"{self.get_event_display()}: {self.source} at {timezone.localtime(self.occurred_at):%H:%M}"

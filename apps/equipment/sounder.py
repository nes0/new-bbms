"""
Sounder tuning: an admin chooses a machine reader's sounder note and volume by ear while commissioning it, because
each reader's loudest note depends on its parts (05 §5.4). While tuning, the machine object says
`sounder.tuning: true` and the reader calls `POST sounder` every 2 seconds, playing whatever it's given each time
`play_id` changes. Tuning ends on Save or Cancel, or by itself after TUNE_FOR with no change from the admin.
"""

from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import Equipment, SounderTuning

TUNE_FOR = timedelta(minutes=15)  # from the admin's last change
MIN_HZ, MAX_HZ = 1000, 6000
MIN_VOLUME, MAX_VOLUME = 0, 100


def _tuning(equipment: Equipment) -> SounderTuning | None:
    return SounderTuning.objects.filter(equipment=equipment).first()


def is_tuning(equipment: Equipment, now=None) -> bool:
    return SounderTuning.objects.filter(equipment=equipment, until__gt=now or timezone.now()).exists()


def saved(equipment: Equipment, now=None) -> dict:
    """`machine.sounder`: the saved settings, never the ones being tried, and whether tuning is on."""
    return {
        "frequency_hz": equipment.sounder_frequency_hz,
        "volume": equipment.sounder_volume,
        "tuning": is_tuning(equipment, now),
    }


def start(equipment: Equipment, now=None) -> SounderTuning:
    """Start (or restart) tuning from the saved settings. The reader plays them once when it starts listening."""
    now = now or timezone.now()
    with transaction.atomic():
        tuning, _ = SounderTuning.objects.select_for_update().get_or_create(equipment=equipment)
        tuning.until = now + TUNE_FOR
        tuning.frequency_hz = equipment.sounder_frequency_hz
        tuning.volume = equipment.sounder_volume
        tuning.pattern = SounderTuning.Pattern.FOB
        tuning.play_id += 1
        tuning.save()
    return tuning


def try_settings(equipment: Equipment, *, frequency_hz=None, volume=None, pattern=None, play=False, now=None) -> bool:
    """The admin changed what's being tried. A new frequency or volume, or `play`, has the reader play it.

    False if tuning isn't on (it ended, or was never started). Values must already be in range.
    """
    now = now or timezone.now()
    with transaction.atomic():
        tuning = SounderTuning.objects.select_for_update().filter(equipment=equipment, until__gt=now).first()
        if tuning is None:
            return False
        changes = {"until": now + TUNE_FOR}
        if frequency_hz is not None and frequency_hz != tuning.frequency_hz:
            changes["frequency_hz"] = frequency_hz
            play = True
        if volume is not None and volume != tuning.volume:
            changes["volume"] = volume
            play = True
        if pattern is not None:
            changes["pattern"] = pattern
        if play:
            changes["play_id"] = F("play_id") + 1
        SounderTuning.objects.filter(pk=tuning.pk).update(**changes)
    return True


def save(equipment: Equipment, now=None) -> bool:
    """Keep the settings being tried, and end tuning. Bumps config_version, so readers re-read the machine.

    False if tuning had already ended: what was being tried then is no longer what the admin hears.
    """
    now = now or timezone.now()
    with transaction.atomic():
        tuning = SounderTuning.objects.select_for_update().filter(equipment=equipment, until__gt=now).first()
        if tuning is None:
            return False
        equipment.sounder_frequency_hz = min(MAX_HZ, max(MIN_HZ, tuning.frequency_hz))
        equipment.sounder_volume = min(MAX_VOLUME, max(MIN_VOLUME, tuning.volume))
        equipment.save(update_fields=["sounder_frequency_hz", "sounder_volume"])
        tuning.until = None
        tuning.save(update_fields=["until"])
    return True


def cancel(equipment: Equipment) -> None:
    """End tuning; the saved settings stay as they were."""
    SounderTuning.objects.filter(equipment=equipment).update(until=None)


def reader_call(equipment: Equipment, *, frequency_hz, volume, played, now=None) -> dict:
    """`POST sounder`: note what the reader last played, and say what to play next (or that tuning is over)."""
    now = now or timezone.now()
    tuning = _tuning(equipment)
    if tuning is None:
        return {"tuning": False}
    # Only the reader's fields: an admin's change arriving at the same moment mustn't be overwritten.
    SounderTuning.objects.filter(pk=tuning.pk).update(
        played=played, played_frequency_hz=frequency_hz, played_volume=volume, reader_called_at=now
    )
    if tuning.until is None or tuning.until <= now:
        return {"tuning": False}
    return {
        "tuning": True,
        "frequency_hz": tuning.frequency_hz,
        "volume": tuning.volume,
        "pattern": tuning.pattern,
        "play_id": tuning.play_id,
    }


def _ms(moment):
    return int(moment.timestamp() * 1000) if moment else None


def snapshot(equipment: Equipment, now=None) -> dict:
    """What the admin page shows: what's being tried, what the reader last played, and the saved settings."""
    now = now or timezone.now()
    tuning = _tuning(equipment)
    on = tuning is not None and tuning.until is not None and tuning.until > now
    return {
        "now": _ms(now),
        "tuning": on,
        "until": _ms(tuning.until) if on else None,
        "saved": {"frequency_hz": equipment.sounder_frequency_hz, "volume": equipment.sounder_volume},
        "trying": (
            {
                "frequency_hz": tuning.frequency_hz,
                "volume": tuning.volume,
                "pattern": tuning.pattern,
                "play_id": tuning.play_id,
            }
            if tuning
            else None
        ),
        "reader": (
            {
                "called_at": _ms(tuning.reader_called_at),
                "played": tuning.played,
                "frequency_hz": tuning.played_frequency_hz,
                "volume": tuning.played_volume,
            }
            if tuning
            else None
        ),
    }

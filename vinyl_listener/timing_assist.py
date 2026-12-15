"""Experimental recognition assistance using Catalog timing and audio evidence."""

import math
from dataclasses import dataclass

from catalog_match import _duration_hint, match_catalog_track


@dataclass(frozen=True)
class TimingWindow:
    record: dict
    generation: int
    earliest: float
    latest: float


def create_window(status, record, result, sample_start, sample_end, now, generation):
    """Return a provisional boundary window or an explicit reason it is unavailable."""
    if status != "selected":
        return None, "no selected Catalog copy"
    if not isinstance(record, dict) or not isinstance(record.get("copy"), dict):
        return None, "invalid Catalog copy"
    if not isinstance(record["copy"].get("vinyl_id"), str) or not record["copy"]["vinyl_id"]:
        return None, "invalid Catalog copy"
    if not isinstance(result, dict) or result.get("source") != "Shazam":
        return None, "no Shazam recognition"
    offset = result.get("shazam_offset_seconds")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)):
        return None, "invalid or missing Shazam offset"
    try:
        offset = float(offset)
    except OverflowError:
        return None, "invalid or missing Shazam offset"
    if not math.isfinite(offset) or offset < 0:
        return None, "invalid or missing Shazam offset"
    if not all(
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        for value in (sample_start, sample_end, now)
    ) or not sample_start <= sample_end <= now:
        return None, "invalid sample timing"
    outcome, match = match_catalog_track(
        record,
        result.get("title"),
        result.get("artist"),
        result.get("isrc"),
    )
    if outcome not in ("possible", "probable"):
        return None, f"Catalog track match is {outcome}"
    duration_status, duration_ms, _ = _duration_hint(match[4])
    if duration_status != "available":
        return None, f"Catalog duration is {duration_status}"
    remaining = duration_ms / 1000 - offset
    if remaining <= 0:
        return None, "offset is outside the Catalog duration"

    # Offset placement within the captured sample is not yet established.
    earliest = sample_start + remaining - 5
    latest = sample_end + remaining + 5
    if now > latest:
        return None, "recognition arrived after the timing window"
    return TimingWindow(record, generation, earliest, latest), None


def boundary_matches(window, status, record, generation, timestamp, audio_boundary):
    """Require both unchanged source/selection and an audio boundary in the window."""
    return (
        window is not None
        and status == "selected"
        and record == window.record
        and generation == window.generation
        and audio_boundary
        and window.earliest <= timestamp <= window.latest
    )

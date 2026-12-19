"""Provisional same-side track projections, without audio or publication side effects."""

from copy import deepcopy
from dataclasses import dataclass
import math

from catalog_match import _duration_hint, _primary_names, match_catalog_track
from timing_assist import create_window


@dataclass(frozen=True)
class ProjectedTrack:
    track_id: str
    title: str
    artist: str
    position: int
    starts_at: float
    duration_ms: int | None


def _artist(record, track):
    credits = track.get("artists")
    if not isinstance(credits, list) or any(not isinstance(credit, dict) for credit in credits):
        return None
    primary = [
        credit for credit in credits
        if isinstance(credit.get("role"), str) and credit["role"].strip().casefold() == "primary"
    ]
    if not primary:
        if _primary_names(record["album"]["artists"]) is None:
            return None
        primary = [
            credit for credit in record["album"]["artists"]
            if isinstance(credit, dict) and isinstance(credit.get("role"), str)
            and credit["role"].strip().casefold() == "primary"
        ]
    if len(primary) != 1 or _primary_names(primary) is None:
        return None
    credit = primary[0]
    credited = credit.get("credited_name")
    artist = credit.get("artist")
    canonical = artist.get("canonical_name") if isinstance(artist, dict) else None
    for name in (credited, canonical):
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


class Projection:
    def __init__(
        self,
        record,
        generation,
        tracks,
        index,
        next_at,
        *,
        runout_timing_trusted=True,
    ):
        self._record = deepcopy(record)
        self._generation = generation
        self._tracks = deepcopy(tracks)
        self._index = index
        self._next_at = next_at
        self.runout_timing_trusted = runout_timing_trusted
        self._stopped = False
        self._side_ended = False

    def near_side_end(self, now):
        return (
            (not self._stopped or self._side_ended)
            and self._index == len(self._tracks) - 1
            and now >= self._next_at - 60
        )

    def near_track_end(self, now):
        return not self._stopped and abs(now - self._next_at) <= 15

    def has_next_track(self):
        return self._index + 1 < len(self._tracks)

    def timing_at(self, now):
        track = self._tracks[self._index]
        duration_status, duration, source = _duration_hint(track)
        if duration_status != "available":
            return None
        start = self._next_at - duration / 1000
        return {
            "track_duration_ms": duration,
            "track_position_ms": max(0, round((now - start) * 1000)),
            "track_duration_source": source,
        }

    def advance(self, status, record, generation, now, force_boundary=False):
        """Return a newly projected track and/or an explicit stop reason."""
        if self._stopped:
            return None, None
        if status != "selected" or record != self._record:
            self._stopped = True
            return None, "Catalog selection changed or became unavailable"
        if generation != self._generation:
            self._stopped = True
            return None, "audio stream changed"
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
            raise ValueError("projection time must be finite")
        if force_boundary:
            if self._index + 1 >= len(self._tracks):
                return None, "audio boundary is on the final Catalog track"
            self._next_at = now

        projected = None
        while now >= self._next_at:
            if self._index + 1 >= len(self._tracks):
                self._stopped = True
                self._side_ended = True
                return None, "projected side ended; runout is not confirmed"
            self._index += 1
            track = self._tracks[self._index]
            artist = _artist(self._record, track)
            if artist is None:
                self._stopped = True
                return None, "projected track artist is unresolved"
            duration_status, duration, _ = _duration_hint(track)
            projected = ProjectedTrack(
                track["track_id"],
                track["title"],
                artist,
                track["position"],
                self._next_at,
                duration if duration_status == "available" else None,
            )
            if duration_status != "available":
                self._stopped = True
                return projected, f"projected track duration is {duration_status}"
            self._next_at += duration / 1000
        return projected, None


def create_projection(status, record, result, sample_start, sample_end, now, generation):
    """Anchor a provisional projection at the start of the recognition sample."""
    offset = result.get("shazam_offset_seconds") if isinstance(result, dict) else None
    valid_timing = all(
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        for value in (sample_start, sample_end, now)
    ) and sample_start <= sample_end <= now
    runout_timing_trusted = offset is not None
    if offset is None:
        result = {**result, "shazam_offset_seconds": 0.0}
        offset = 0.0
    if (
        valid_timing and isinstance(offset, (int, float)) and not isinstance(offset, bool)
        and -(sample_end - sample_start) <= offset < 0
    ):
        result = {**result, "shazam_offset_seconds": 0.0}
    _, reason = create_window(
        status, record, result, sample_start, sample_end, now, generation
    )
    if reason in (
        "offset is outside the Catalog duration",
        "recognition arrived after the timing window",
    ):
        runout_timing_trusted = False
        result = {**result, "shazam_offset_seconds": 0.0}
        _, reason = create_window(
            status, record, result, sample_start, sample_end, now, generation
        )
    if reason:
        return None, reason
    _, match = match_catalog_track(
        record, result["title"], result["artist"], result.get("isrc")
    )
    track_id, disc_number, side_label, _, _ = match
    sides = [
        side
        for disc in record["discs"]
        if disc.get("disc_number") == disc_number
        for side in disc["sides"]
        if side.get("side_label") == side_label
    ]
    if len(sides) != 1:
        return None, "ambiguous Catalog side"
    tracks = sides[0]["tracks"]
    if any(
        not isinstance(track.get("track_id"), str) or not track["track_id"]
        or not isinstance(track.get("title"), str) or not track["title"].strip()
        or not isinstance(track.get("position"), int) or isinstance(track["position"], bool)
        or track["position"] < 1
        for track in tracks
    ):
        return None, "invalid Catalog track order"
    positions = [track["position"] for track in tracks]
    ids = [track["track_id"] for track in tracks]
    if len(set(positions)) != len(positions) or len(set(ids)) != len(ids):
        return None, "ambiguous Catalog track order"
    tracks = sorted(tracks, key=lambda track: track["position"])
    index = next(i for i, track in enumerate(tracks) if track["track_id"] == track_id)
    _, duration, _ = _duration_hint(match[4])
    next_at = sample_start + duration / 1000 - result["shazam_offset_seconds"]
    if now >= next_at:
        return None, "recognition arrived after the projected track end"
    return Projection(
        record,
        generation,
        tracks,
        index,
        next_at,
        runout_timing_trusted=runout_timing_trusted,
    ), None

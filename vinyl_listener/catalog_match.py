"""Diagnostic-only comparisons between recognized metadata and a selected record."""

import unicodedata


def _normalized(value):
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _primary_names(credits):
    if not isinstance(credits, list) or any(not isinstance(credit, dict) for credit in credits):
        return None
    primary = [credit for credit in credits if _normalized(credit.get("role")) == "primary"]
    if len(primary) != 1:
        return None
    credit = primary[0]
    artist = credit.get("artist")
    if not isinstance(artist, dict):
        return None
    names = {_normalized(credit.get("credited_name")), _normalized(artist.get("canonical_name"))}
    names.discard("")
    return names or None


def match_catalog_track(record, title, artist):
    """Return a possible unique text match, ambiguity, or an unresolved result."""
    title = _normalized(title)
    artist = _normalized(artist)
    if not title or not artist or title in ("unknown", "unknown track") or artist in ("unknown", "unknown artist"):
        return "unresolved", None
    if not isinstance(record, dict) or not isinstance(record.get("album"), dict):
        return "invalid", None
    album_credits = record["album"].get("artists")
    discs = record.get("discs")
    if not isinstance(album_credits, list) or not isinstance(discs, list):
        return "invalid", None

    album_names = _primary_names(album_credits)
    matches = []
    uncertain = False
    for disc in discs:
        if not isinstance(disc, dict) or not isinstance(disc.get("sides"), list):
            return "invalid", None
        for side in disc["sides"]:
            if not isinstance(side, dict) or not isinstance(side.get("tracks"), list):
                return "invalid", None
            for track in side["tracks"]:
                if (
                    not isinstance(track, dict)
                    or not isinstance(track.get("title"), str)
                    or not isinstance(track.get("artists"), list)
                ):
                    return "invalid", None
                if _normalized(track["title"]) != title:
                    continue
                credits = track["artists"]
                if any(not isinstance(credit, dict) for credit in credits):
                    return "invalid", None
                has_primary = any(_normalized(credit.get("role")) == "primary" for credit in credits)
                names = _primary_names(credits) if has_primary else album_names
                if names is None:
                    uncertain = True
                elif artist in names:
                    track_id = track.get("track_id")
                    disc_number = disc.get("disc_number")
                    label = side.get("side_label")
                    position = track.get("position")
                    if (
                        not isinstance(track_id, str) or not track_id
                        or not isinstance(disc_number, int) or isinstance(disc_number, bool) or disc_number < 1
                        or not isinstance(label, str) or not label
                        or not isinstance(position, int) or isinstance(position, bool) or position < 1
                    ):
                        return "invalid", None
                    matches.append((track_id, disc_number, label, position, track))
    if uncertain:
        return "unresolved", None
    if len(matches) > 1:
        return "ambiguous", None
    if not matches:
        return "unresolved", None
    return "possible", matches[0]


def recognition_payload(result, artwork, recognized_at, monitor):
    """Build a recognition snapshot without claiming that it is still playing."""
    payload = {
        "title": result["title"],
        "artist": result["artist"],
        "album_art": artwork,
        "recognized_at": recognized_at,
        "catalog_status": "disabled",
        "catalog_match": "unavailable",
        "catalog_copy_id": None,
    }
    if monitor is None:
        return payload

    status, record = monitor.snapshot()
    payload["catalog_status"] = status
    if status == "selected":
        outcome, _ = match_catalog_track(record, result["title"], result["artist"])
        payload["catalog_match"] = outcome
        album = record.get("album") if isinstance(record, dict) else None
        if isinstance(album, dict):
            payload["album"] = album.get("title")
            images = album.get("images")
            if isinstance(images, list):
                for image in images:
                    if (
                        isinstance(image, dict)
                        and image.get("is_primary")
                        and isinstance(image.get("external_url"), str)
                    ):
                        payload["album_art"] = image["external_url"]
                        break
        if isinstance(record, dict) and isinstance(record.get("copy"), dict):
            payload["catalog_copy_id"] = record["copy"].get("vinyl_id")
    return payload


def _duration_hint(track):
    for field, kind in (
        ("verified_duration_ms", "verified"),
        ("catalog_duration_ms", "catalog"),
        ("printed_duration_ms", "printed"),
    ):
        value = track.get(field)
        if value is not None:
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                return "invalid", None, None
            return "available", value, kind
    return "missing", None, None


def log_catalog_match(monitor, result, log):
    status, record = monitor.snapshot()
    if status != "selected":
        return
    outcome, track = match_catalog_track(record, result.get("title"), result.get("artist"))
    if outcome == "possible":
        _, disc, side, position, track_data = track
        log(
            f"Catalog tracklist: one possible metadata match at disc {disc}, side {side}, "
            f"position {position}; not proof of identity."
        )
        duration_status, duration, kind = _duration_hint(track_data)
        if duration_status == "available":
            minutes, remainder = divmod(duration, 60000)
            seconds, milliseconds = divmod(remainder, 1000)
            log(
                f"Catalog timing hint: {kind} duration {minutes}:{seconds:02d}.{milliseconds:03d}; "
                "playback position and end time are unknown."
            )
        elif duration_status == "invalid":
            log("Catalog timing hint unavailable: invalid duration data.")
        else:
            log("Catalog timing hint unavailable: no duration is stored.")
    elif outcome == "ambiguous":
        log("Catalog tracklist: recognized metadata matches multiple tracks; unresolved.")
    elif outcome == "invalid":
        log("Catalog tracklist: invalid selected-record data; comparison unavailable.")
    else:
        log("Catalog tracklist: no unambiguous metadata match; unresolved.")

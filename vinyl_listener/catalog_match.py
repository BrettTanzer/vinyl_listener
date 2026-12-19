"""Diagnostic-only comparisons between recognized metadata and a selected record."""

import re
import unicodedata


def _normalized(value):
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value).casefold()
    value = value.replace("\u2018", "'").replace("\u2019", "'")
    return " ".join(value.split())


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


def _primary_display_name(credits):
    if not isinstance(credits, list):
        return None
    primary = [
        credit
        for credit in credits
        if isinstance(credit, dict) and _normalized(credit.get("role")) == "primary"
    ]
    if len(primary) != 1:
        return None
    credit = primary[0]
    artist = credit.get("artist")
    if not isinstance(artist, dict):
        return None
    credited = credit.get("credited_name")
    canonical = artist.get("canonical_name")
    return credited if isinstance(credited, str) and credited.strip() else canonical


def _catalog_display_title(record, recognized_title):
    if not isinstance(record, dict):
        return None
    provider_base = re.sub(
        r"\s+\([^)]+\)\s*$", "", recognized_title.strip()
    )
    provider_keys = _title_keys(provider_base)
    matches = []
    for disc in record.get("discs", []):
        if not isinstance(disc, dict):
            continue
        for side in disc.get("sides", []):
            if not isinstance(side, dict):
                continue
            for track in side.get("tracks", []):
                if not isinstance(track, dict):
                    continue
                title = track.get("title")
                if isinstance(title, str) and _title_keys(title).intersection(provider_keys):
                    base = re.sub(r"\s+\([^)]+\)\s*$", "", title.strip())
                    matches.append(base)
    bases = {_normalized(value) for value in matches if value}
    if len(bases) != 1:
        return None
    return next(base for base in matches if _normalized(base) == next(iter(bases)))


def _title_with_provider_ordinal(value):
    title = _normalized(value)
    match = re.fullmatch(
        r"(?P<title>.+?)\s+\(session\s+(?P<ordinal>[1-9][0-9]*)\)",
        title,
    )
    if match is None:
        return title, None
    return match.group("title"), int(match.group("ordinal"))


def _artist_keys(value):
    normalized_value = _normalized(value)
    keys = {normalized_value}
    unqualified = re.sub(r"\s+\([1-9][0-9]*\)$", "", normalized_value).strip()
    if unqualified:
        keys.add(unqualified)
    if normalized_value.startswith("the "):
        keys.add(normalized_value[4:].strip())
    keys.update(value.replace(" & ", " and ") for value in tuple(keys))
    keys.update(re.sub(r"[\W_]+", " ", value).strip() for value in tuple(keys))
    return {value for value in keys if value}


def _title_keys(value):
    normalized_value = _normalized(value)
    keys = {normalized_value}
    qualified = re.fullmatch(r"(?P<base>.+?)\s+\([^)]+\)", normalized_value)
    if qualified:
        keys.add(qualified.group("base").strip())
    keys.update(value.replace(" & ", " and ") for value in tuple(keys))
    keys.update(re.sub(r"[\W_]+", " ", value).strip() for value in tuple(keys))
    return {value for value in keys if value}


def _normalized_isrc(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def match_catalog_track(record, title, artist, isrc=None):
    """Return a possible unique text match, ambiguity, or an unresolved result."""
    title, provider_ordinal = _title_with_provider_ordinal(title)
    title_matches = _title_keys(title)
    artist_matches = _artist_keys(artist)
    if not title or not artist_matches or title in ("unknown", "unknown track") or any(
        value in ("unknown", "unknown artist") for value in artist_matches
    ):
        return "unresolved", None
    if not isinstance(record, dict) or not isinstance(record.get("album"), dict):
        return "invalid", None
    album_credits = record["album"].get("artists")
    discs = record.get("discs")
    if not isinstance(album_credits, list) or not isinstance(discs, list):
        return "invalid", None

    album_names = _primary_names(album_credits)
    if album_names is not None:
        album_names = set().union(*(_artist_keys(name) for name in album_names))
    title_matches_found = []
    isrc_matches = []
    recognized_isrc = _normalized_isrc(isrc)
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
                identifiers = track.get("identifiers", [])
                if not isinstance(identifiers, list):
                    return "invalid", None
                track_isrcs = {
                    _normalized_isrc(item.get("value"))
                    for item in identifiers
                    if isinstance(item, dict) and item.get("identifier_type") == "isrc"
                }
                track_isrcs.discard("")
                if recognized_isrc and recognized_isrc in track_isrcs:
                    track_id = track.get("track_id")
                    disc_number = disc.get("disc_number")
                    label = side.get("side_label")
                    position = track.get("position")
                    if (
                        not isinstance(track_id, str) or not track_id
                        or not isinstance(disc_number, int) or isinstance(disc_number, bool)
                        or disc_number < 1
                        or not isinstance(label, str) or not label
                        or not isinstance(position, int) or isinstance(position, bool)
                        or position < 1
                    ):
                        return "invalid", None
                    isrc_matches.append((track_id, disc_number, label, position, track))
                if not _title_keys(track["title"]).intersection(title_matches):
                    continue
                credits = track["artists"]
                if any(not isinstance(credit, dict) for credit in credits):
                    return "invalid", None
                has_primary = any(_normalized(credit.get("role")) == "primary" for credit in credits)
                names = _primary_names(credits) if has_primary else album_names
                if has_primary and names is not None:
                    names = set().union(*(_artist_keys(name) for name in names))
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
                title_matches_found.append(
                    ((track_id, disc_number, label, position, track), names)
                )
    if len(isrc_matches) == 1:
        return "possible", isrc_matches[0]
    if len(isrc_matches) > 1:
        return "ambiguous", None
    if len(title_matches_found) == 1:
        return "possible", title_matches_found[0][0]
    if len(title_matches_found) > 1:
        ordered_matches = sorted(
            (match for match, _names in title_matches_found),
            key=lambda item: (item[1], item[2], item[3], item[0]),
        )
        artist_matches_found = [
            match
            for match, names in title_matches_found
            if names is not None and artist_matches.intersection(names)
        ]
        if len(artist_matches_found) == 1:
            return "possible", artist_matches_found[0]
        if provider_ordinal is not None and provider_ordinal <= len(ordered_matches):
            return "probable", ordered_matches[provider_ordinal - 1]
        if provider_ordinal is not None:
            return "unresolved", None
        return "ambiguous" if len(title_matches_found) > 1 else "unresolved", None
    return "unresolved", None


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
        outcome, match = match_catalog_track(
            record, result["title"], result["artist"], result.get("isrc")
        )
        payload["catalog_match"] = outcome
        album = record.get("album") if isinstance(record, dict) else None
        if isinstance(album, dict):
            payload["album"] = album.get("title")
            catalog_artist = _primary_display_name(album.get("artists"))
            if isinstance(catalog_artist, str) and catalog_artist.strip():
                payload["artist"] = catalog_artist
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
            if match is not None and isinstance(match[4], dict):
                catalog_title = match[4].get("title")
                if isinstance(catalog_title, str) and catalog_title.strip():
                    payload["title"] = re.sub(
                        r"\s+\([^)]+\)\s*$", "", catalog_title.strip()
                    )
            elif outcome == "ambiguous":
                catalog_title = _catalog_display_title(record, result["title"])
                if catalog_title:
                    payload["title"] = catalog_title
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
    outcome, track = match_catalog_track(
        record, result.get("title"), result.get("artist"), result.get("isrc")
    )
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
    elif outcome == "probable":
        log(
            "Catalog tracklist: provider qualifier identifies a probable duplicate "
            "occurrence; timing is provisional."
        )
    elif outcome == "ambiguous":
        log("Catalog tracklist: recognized metadata matches multiple tracks; unresolved.")
    elif outcome == "invalid":
        log("Catalog tracklist: invalid selected-record data; comparison unavailable.")
    else:
        log("Catalog tracklist: no unambiguous metadata match; unresolved.")

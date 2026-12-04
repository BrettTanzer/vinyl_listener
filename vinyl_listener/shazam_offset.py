import math


def first_match_offset(response):
    """Return the raw first-match offset, or None when it is unavailable."""
    if not isinstance(response, dict):
        return None
    matches = response.get("matches")
    if not isinstance(matches, list) or not matches or not isinstance(matches[0], dict):
        return None
    offset = matches[0].get("offset")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)):
        return None
    try:
        offset = float(offset)
    except OverflowError:
        return None
    if not math.isfinite(offset):
        return None
    return offset

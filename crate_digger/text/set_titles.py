"""Set titles written as 'DJ @ Venue, Event, Country 2026-04-09', the convention of DJ
set listings and of sets added by hand."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from crate_digger.text.normalise import safe_split_artists

DJ_SPLIT_RE = re.compile(r"\s+(?:b2b|b3b|vs\.?|x)\s+|\s*&\s*|\s*,\s*", re.I)
TRAILING_DATE_RE = re.compile(r"\s*\d{4}-\d{2}-\d{2}\s*$")
ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")


def selector_from_title(title: str | None) -> str | None:
    """The DJ part of a set title such as 'DJ @ Venue' or 'DJ - Show 012'."""
    if not title:
        return None
    title = title.strip()
    for separator in (" @ ", " - "):
        if separator in title:
            return title.split(separator, maxsplit=1)[0].strip() or None
    return title or None


def djs_from_title(title: str, duos: Sequence[str] = ()) -> list[str]:
    selector = selector_from_title(title) or ""
    names = safe_split_artists(selector, DJ_SPLIT_RE, duos)
    return [name.strip() for name in names if name.strip()]


def event_from_title(title: str) -> str | None:
    """Return the venue or event part of 'DJ @ Venue, Event, Country 2026-04-09'."""
    if " @ " not in title:
        return None
    event = TRAILING_DATE_RE.sub("", title.split(" @ ", maxsplit=1)[1]).strip(" ,")
    return event or None


def first_date(*texts: str | None) -> str | None:
    """The first valid ISO date found in the texts, in order, as YYYY-MM-DD."""
    for text in texts:
        if match := ISO_DATE_RE.search(text or ""):
            try:
                return date(*map(int, match.groups())).isoformat()
            except ValueError:
                continue
    return None

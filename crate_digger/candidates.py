from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from rapidfuzz import fuzz

from crate_digger.normalise import clean_token, normalise_artist

UNKNOWN_TRACK_RE = re.compile(r"^\s*id\s*$", re.I)
BRACKET_CONTENT_RE = re.compile(r"[\[(]([^\])]+)[\])]")
CREDIT_RE = re.compile(
    r"^(?P<artist>.+?)\s+(?P<kind>remix|edit|bootleg|vip|dub|rework|flip|refix)$",
    re.I,
)


@dataclass(frozen=True)
class AffinityArtist:
    artist: str
    canonical_artist: str
    priority_score: float


@dataclass(frozen=True)
class TitleCreditMatch:
    artist: str
    matched_artist: str
    credit_type: str
    priority_score: float
    match_score: int


DASH_CREDIT_RE = re.compile(
    r"\s*-\s*(?P<artist>.+?)\s+(?P<kind>remix|edit|bootleg|vip|dub|rework|flip|refix)$",
    re.I,
)


def is_unknown_track(artist: str, title: str) -> bool:
    return bool(UNKNOWN_TRACK_RE.match(title)) or (
        bool(UNKNOWN_TRACK_RE.match(artist)) and bool(UNKNOWN_TRACK_RE.match(title))
    )


def selector_from_tracklist_title(title: str | None) -> str | None:
    if not title:
        return None
    title = title.strip()
    if " @ " in title:
        return title.split(" @ ", maxsplit=1)[0].strip() or None
    if " - " in title:
        return title.split(" - ", maxsplit=1)[0].strip() or None
    return title or None


def extract_title_credits(title: str) -> list[tuple[str, str]]:
    credits: list[tuple[str, str]] = []
    for match in BRACKET_CONTENT_RE.finditer(title):
        content = match.group(1).strip()
        credit = CREDIT_RE.match(content)
        if not credit:
            continue
        artist = credit.group("artist").strip()
        if is_unknown_track("", artist) or artist.isdigit():
            continue
        credits.append((artist, credit.group("kind").lower()))

    # Check for trailing credit info without brackets
    dash_match = DASH_CREDIT_RE.search(title)
    if dash_match and not credits:
        artist = dash_match.group("artist").strip()
        if not is_unknown_track("", artist):
            credits.append((artist, dash_match.group("kind").lower()))

    return credits


def match_title_credits(
    title: str,
    affinity_artists: list[AffinityArtist],
    threshold: int = 90,
) -> list[TitleCreditMatch]:
    matches: list[TitleCreditMatch] = []
    for artist, credit_type in extract_title_credits(title):
        canonical_credit = normalise_artist(artist, split_on_joiners=False)
        if not canonical_credit:
            continue
        for affinity_artist in affinity_artists:
            affinity_parts = [part.strip() for part in affinity_artist.canonical_artist.split()]
            credit_parts = [part.strip() for part in canonical_credit.split()]
            if len(affinity_parts) > len(credit_parts):
                continue
            score = int(fuzz.token_set_ratio(canonical_credit, affinity_artist.canonical_artist))
            if score < threshold:
                continue
            matches.append(
                TitleCreditMatch(
                    artist=artist,
                    matched_artist=affinity_artist.artist,
                    credit_type=credit_type,
                    priority_score=affinity_artist.priority_score,
                    match_score=score,
                )
            )
    return sorted(
        matches, key=lambda match: (match.priority_score, match.match_score), reverse=True
    )


def compact_unique(values: list[str], limit: int = 3) -> str:
    unique: list[str] = []
    for value in values:
        value = value.strip()
        if value and value not in unique:
            unique.append(value)
    if len(unique) <= limit:
        return "; ".join(unique)
    return f"{'; '.join(unique[:limit])} +{len(unique) - limit} more"


def context_list_value(context: dict[str, Any], key: str) -> list[str]:
    value = context.get(key)
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if value:
        return [str(value)]
    return []


def canonical_clean(value: str) -> str:
    return clean_token(value)

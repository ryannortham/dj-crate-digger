"""Artist and title normalisation and credit parsing."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

ARTIST_SPLIT_RE = re.compile(
    r"\s+(?:feat\.?|ft\.?|featuring|with|vs\.?|x|pres\.?|presents)\s+|\s*&\s*|\s*,\s*", re.I
)
ARTIST_SPLIT_NO_JOINERS_RE = re.compile(r"\s*,\s*", re.I)
BRACKET_RE = re.compile(r"[\[(]([^\])]+)[\])]")
PUNCT_RE = re.compile(r"[^a-z0-9\s]")
SPACE_RE = re.compile(r"\s+")
UNKNOWN_TRACK_RE = re.compile(r"^\s*id\s*$", re.I)
CREDIT_KINDS = r"remix|edit|bootleg|vip|dub|rework|flip|refix"
CREDIT_RE = re.compile(rf"^(?P<artist>.+?)\s+(?P<kind>{CREDIT_KINDS})$", re.I)
DASH_CREDIT_RE = re.compile(rf"\s*-\s*(?P<artist>.+?)\s+(?P<kind>{CREDIT_KINDS})$", re.I)

THROWAWAY_TITLE_TERMS = {
    "original mix",
    "extended mix",
    "radio edit",
    "club mix",
    "clean",
    "dirty",
    "remaster",
    "remastered",
    "explicit",
}

SIGNAL_TERMS = {"remix", "vip", "bootleg", "edit", "dub", "rework", "mashup"}


def artist_name_pattern(name: str) -> str:
    """Match a complete name across punctuation variants of the same person key."""
    words = re.findall(r"\w+", name)
    body = r"\W+".join(re.escape(word) for word in words) if words else re.escape(name)
    return r"(?<!\w)" + body + r"(?!\w)"


def safe_split_artists(
    text: str, regex: re.Pattern | None = None, duos: Sequence[str] = ()
) -> list[str]:
    """Split on artist joiners, keeping the given duos such as 'Chase & Status' whole."""
    if regex is None:
        regex = ARTIST_SPLIT_RE

    if not duos:
        return regex.split(text)

    placeholders: dict[str, str] = {}
    current_text = text
    for duo in sorted(set(duos), key=len, reverse=True):
        if not duo.strip():
            continue

        def protect(match):
            placeholder = f"__DUO_{len(placeholders)}__"
            placeholders[placeholder] = match.group()
            return placeholder

        current_text = re.sub(artist_name_pattern(duo), protect, current_text, flags=re.I)

    restored_parts = []
    for part in regex.split(current_text):
        for placeholder, original in placeholders.items():
            part = part.replace(placeholder, original)
        restored_parts.append(part)
    return restored_parts


def ascii_fold(value: str) -> str:
    normalised = unicodedata.normalize(
        "NFKD", value.translate(str.maketrans({"æ": "ae", "Æ": "AE"}))
    )
    return normalised.encode("ascii", "ignore").decode("ascii")


def clean_token(value: str) -> str:
    value = ascii_fold(value).lower()
    value = value.replace("’", "'")
    value = PUNCT_RE.sub(" ", value)
    return SPACE_RE.sub(" ", value).strip()


def normalise_artist(artist: str, split_on_joiners: bool = True, duos: Sequence[str] = ()) -> str:
    splitter = ARTIST_SPLIT_RE if split_on_joiners else ARTIST_SPLIT_NO_JOINERS_RE
    parts = [
        clean_token(part)
        for part in safe_split_artists(artist, splitter, duos)
        if clean_token(part)
    ]
    unique = sorted(set(parts))
    return " ".join(unique)


def _keep_bracket_content(content: str) -> str:
    cleaned = clean_token(content)
    if cleaned in THROWAWAY_TITLE_TERMS:
        return ""
    if any(term in cleaned.split() or term in cleaned for term in SIGNAL_TERMS):
        return f" {cleaned}"
    return ""


def normalise_title(title: str) -> str:
    title = BRACKET_RE.sub(lambda match: _keep_bracket_content(match.group(1)), title)
    cleaned = clean_token(title)
    words = cleaned.split()
    for term in THROWAWAY_TITLE_TERMS:
        term_words = term.split()
        if len(words) >= len(term_words) and words[-len(term_words) :] == term_words:
            words = words[: -len(term_words)]
    return " ".join(words).strip()


def canonical_key(
    artist: str, title: str, split_artist_joiners: bool = True, duos: Sequence[str] = ()
) -> tuple[str, str, str]:
    canonical_artist = normalise_artist(artist, split_artist_joiners, duos)
    canonical_title = normalise_title(title)
    return canonical_artist, canonical_title, f"{canonical_artist}:{canonical_title}"


def is_unknown_track(title: str) -> bool:
    """An unidentified track, listed as 'ID - ID' or 'Artist - ID'."""
    return bool(UNKNOWN_TRACK_RE.match(title))


def extract_title_credits(title: str) -> list[tuple[str, str]]:
    """(artist, kind) credits such as ('Odd Mob', 'remix') from a track title."""
    credits: list[tuple[str, str]] = []
    for match in BRACKET_RE.finditer(title):
        credit = CREDIT_RE.match(match.group(1).strip())
        if not credit:
            continue
        artist = re.sub(r"\s+extended(?:\s+mix)?$", "", credit.group("artist"), flags=re.I).strip()
        if clean_token(artist) in {
            "extended",
            "original",
            "radio",
            "club",
            "drum bass",
            "drum and bass",
            "dnb",
        }:
            continue
        if UNKNOWN_TRACK_RE.match(artist) or artist.isdigit():
            continue
        credits.append((artist, credit.group("kind").lower()))
    dash_match = DASH_CREDIT_RE.search(title)
    if dash_match and not credits:
        artist = re.sub(
            r"\s+extended(?:\s+mix)?$", "", dash_match.group("artist"), flags=re.I
        ).strip()
        if clean_token(artist) in {
            "extended",
            "original",
            "radio",
            "club",
            "drum bass",
            "drum and bass",
            "dnb",
        }:
            return credits
        if not UNKNOWN_TRACK_RE.match(artist):
            credits.append((artist, dash_match.group("kind").lower()))
    return credits

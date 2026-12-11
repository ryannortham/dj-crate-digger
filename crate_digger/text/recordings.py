"""Recording identity: format labels may vary, but versions are not interchangeable."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from functools import lru_cache

from crate_digger.text.normalise import BRACKET_RE, clean_token, normalise_artist

VERSION = re.compile(
    r"\b(remix|edit|bootleg|vip|dub|rework|flip|refix|mashup|mix|acappella|acapella|instrumental|live)\b"
)
FORMATS = {"original mix", "extended mix", "original", "extended"}


def _version(content: str) -> str:
    content = re.sub(r"\bextended\s+", "", content, flags=re.I).strip()
    match = re.fullmatch(
        r"(.+?)\s+(remix|edit|bootleg|vip|dub|rework|flip|refix|mix)", content, re.I
    )
    if not match:
        return clean_token(content)
    credit, kind = match.groups()
    credit = normalise_artist(credit)
    kind = kind.lower()
    # A named mix and that person's remix are the same version. Generic format
    # labels (Club Mix, Radio Mix, VIP Mix) carry no such artist identity.
    if kind == "mix" and credit not in {"club", "radio", "vip", "dub", "instrumental", "live"}:
        kind = "remix"
    return f"{credit} {kind}"


@lru_cache(maxsize=32768)
def recording_title(title: str) -> tuple[str, tuple[str, ...]]:
    versions = []

    def label(content: str) -> str:
        cleaned = clean_token(content)
        if cleaned in FORMATS:
            return " "
        if VERSION.search(cleaned):
            parts = content.split("/")
            # Only split explicitly labelled layers, never an ambiguous slash in a name.
            if not all(VERSION.search(clean_token(part)) for part in parts):
                parts = [content]
            versions.extend(_version(part.strip()) for part in parts)
            return " "
        return " " + cleaned + " "

    title = BRACKET_RE.sub(lambda m: label(m.group(1)), title)
    parts = re.split(r"\s+-\s+", title)
    if len(parts) > 1 and VERSION.search(clean_token(parts[-1])):
        label(parts.pop())
    title = clean_token(" ".join(parts))
    for term in sorted(FORMATS, key=len, reverse=True):
        if title.endswith(" " + term):
            title = title[: -len(term)].strip()
            break
    # Unknown boundaries are kept conservative, never matched to an original.
    if title and VERSION.fullmatch(title.split()[-1]):
        versions.append(title.split()[-1])
    return title, tuple(sorted(set(versions)))


def recording_key(artist: str, title: str, duos: Sequence[str] = ()) -> str:
    return json.dumps(
        (normalise_artist(artist, duos=duos), *recording_title(title)), ensure_ascii=False
    )

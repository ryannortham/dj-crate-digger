"""Matching a track to a provider's search results, shared by every provider."""

from __future__ import annotations

import re
from collections.abc import Sequence

from rapidfuzz import fuzz

from crate_digger.providers.provider import Candidate
from crate_digger.text.normalise import canonical_key, extract_title_credits

REMIX_KINDS = {"remix", "edit", "rework", "flip", "refix"}


def search_queries(artist: str, title: str) -> list[str]:
    """Query variants that improve search recall."""
    main_artist = re.split(r"\s*[&,]\s*| ft\. | feat\. ", artist, flags=re.I)[0].strip()

    def clean(value: str) -> str:
        return re.sub(r"\s*&\s*", " ", value).strip()

    queries = [
        f"{artist} {title}",
        f"{main_artist} {title}",
        f"{clean(artist)} {title}",
        f"{clean(main_artist)} {title}",
        f"{main_artist} {re.sub(r'\(.*\)', '', title).strip()}",
    ]
    return list(dict.fromkeys(queries))


def _artist_key(name: str, duos: Sequence[str] = ()) -> str:
    return canonical_key(name, "", split_artist_joiners=False, duos=duos)[0]


def version_credits_match(
    target_title: str,
    candidate_title: str,
    candidate_artists: list[str] | None = None,
    duos: Sequence[str] = (),
) -> bool:
    """A remix or edit only matches a candidate carrying the same credit."""
    target_credits = extract_title_credits(target_title)
    if not target_credits:
        return True
    target_terms = {(_artist_key(artist, duos), kind) for artist, kind in target_credits}
    candidate_terms = {
        (_artist_key(artist, duos), kind) for artist, kind in extract_title_credits(candidate_title)
    }
    if target_terms & candidate_terms:
        return True
    return any(
        kind in REMIX_KINDS
        and fuzz.token_set_ratio(_artist_key(artist, duos), _artist_key(target, duos)) > 90
        for artist in candidate_artists or []
        for target, kind in target_credits
    )


def best_match(
    candidates: list[Candidate], artist: str, title: str, duos: Sequence[str] = ()
) -> tuple[Candidate, int] | None:
    """The candidate scoring highest (0-100) against the track, among those whose remix or edit
    credits agree."""
    target = canonical_key(artist, title, duos=duos)[2]
    best: tuple[Candidate, int] | None = None
    for candidate in candidates:
        full_title = f"{candidate.title} - {candidate.version}".strip(" -")
        if not version_credits_match(title, full_title, candidate.artists, duos):
            continue
        key = canonical_key(", ".join(candidate.artists), full_title, duos=duos)[2]
        score = int(fuzz.token_set_ratio(target, key))
        if best is None or score > best[1]:
            best = (candidate, score)
    return best

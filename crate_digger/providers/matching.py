"""Matching a track to a provider's search results, shared by every provider."""

from __future__ import annotations

import re
from collections.abc import Sequence

from rapidfuzz import fuzz

from crate_digger.providers.provider import Candidate
from crate_digger.text.normalise import normalise_artist
from crate_digger.text.recordings import recording_title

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


def version_credits_match(
    target_title: str,
    candidate_title: str,
    candidate_artists: list[str] | None = None,
    duos: Sequence[str] = (),
) -> bool:
    """A remix or edit only matches a candidate carrying the same credit."""
    # A provider's artist list can include uploaders, featured artists or remixers. It is
    # insufficient proof of a version: require the same explicit recording label.
    return recording_title(target_title)[1] == recording_title(candidate_title)[1]


def best_match(
    candidates: list[Candidate], artist: str, title: str, duos: Sequence[str] = ()
) -> tuple[Candidate, int] | None:
    """The candidate scoring highest (0-100) against the track, among those whose remix or edit
    credits agree."""
    target = recording_title(title)[0]
    artist_key = normalise_artist(artist, duos=duos)
    best: tuple[Candidate, int] | None = None
    for candidate in candidates:
        full_title = f"{candidate.title} - {candidate.version}".strip(" -")
        if not version_credits_match(title, full_title, candidate.artists, duos):
            continue
        key = recording_title(full_title)[0]
        artist_score = fuzz.token_set_ratio(
            artist_key, normalise_artist(", ".join(candidate.artists), duos=duos)
        )
        title_score = fuzz.ratio(target, key)
        score = int(min(artist_score, title_score))
        if best is None or score > best[1]:
            best = (candidate, score)
    return best

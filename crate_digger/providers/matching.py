"""Matching a track to a provider's search results, shared by every provider."""

from __future__ import annotations

import re
from collections.abc import Sequence

from rapidfuzz import fuzz

from crate_digger.providers.provider import Candidate
from crate_digger.text.normalise import (
    BRACKET_RE,
    extract_title_credits,
    normalise_artist,
    safe_split_artists,
)
from crate_digger.text.recordings import recording_title

PART_NUMBERS = dict(
    zip(
        [
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ],
        range(1, 21),
        strict=True,
    )
)
PART_NUMBERS.update(
    dict(
        zip(
            [
                "i",
                "ii",
                "iii",
                "iv",
                "v",
                "vi",
                "vii",
                "viii",
                "ix",
                "x",
                "xi",
                "xii",
                "xiii",
                "xiv",
                "xv",
                "xvi",
                "xvii",
                "xviii",
                "xix",
                "xx",
            ],
            range(1, 21),
            strict=True,
        )
    )
)
PART_RE = re.compile(r"\b(?:part|pt)\.?\s*[-:]?\s*(\d+|" + "|".join(PART_NUMBERS) + r")\b", re.I)


def _part_number(match: re.Match) -> str:
    number = match[1].lower()
    return str(int(number) if number.isdigit() else PART_NUMBERS[number])


def _parts(title: str) -> set[str]:
    return {_part_number(match) for match in PART_RE.finditer(title)}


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
) -> bool:
    """Require the same version credit, allowing named remix/edit spelling differences."""

    # A provider's artist list can include uploaders, featured artists or remixers. It is
    # insufficient proof of a version: require the same explicit recording label.
    def versions(value: str) -> set[str]:
        result = set()
        for label in recording_title(value)[1]:
            credit, _, kind = label.rpartition(" ")
            if (
                credit
                and kind in {"remix", "edit"}
                and credit not in {"club", "radio", "vip", "dub", "instrumental", "live"}
            ):
                label = f"{credit} remix"
            result.add(label)
        return result

    return _parts(target_title) == _parts(candidate_title) and versions(target_title) == versions(
        candidate_title
    )


def _matching_title(title: str) -> str:
    """Ignore explicit featured-artist credits only for provider title comparison."""
    feature = r"(?:feat\.?|ft\.?|featuring)\s+\S"
    title = BRACKET_RE.sub(
        lambda match: " " if re.match(feature, match.group(1).strip(), re.I) else match.group(0),
        title,
    )
    key = recording_title(title)[0]
    key = re.split(r"\s+(?:feat|ft|featuring)\s+", key, maxsplit=1)[0]
    return PART_RE.sub(lambda match: "part " + _part_number(match), key)


def best_match(
    candidates: list[Candidate], artist: str, title: str, duos: Sequence[str] = ()
) -> tuple[Candidate, int] | None:
    """The candidate scoring highest (0-100) against the track, among those whose remix or edit
    credits agree."""
    target = _matching_title(title)
    artist_key = normalise_artist(artist, duos=duos)
    primary_credit = re.split(
        r"\s+(?:feat\.?|ft\.?|featuring|aka|a\.k\.a\.)\s+", artist, maxsplit=1, flags=re.I
    )[0]
    primary_names = [
        normalise_artist(name, duos=duos)
        for name in safe_split_artists(primary_credit, duos=duos)
        if name.strip()
    ]
    best: tuple[Candidate, int] | None = None
    for candidate in candidates:
        full_title = f"{candidate.title} - {candidate.version}".strip(" -")
        # Compare untouched version labels before removing any featured-artist text.
        if not version_credits_match(title, full_title):
            continue
        key = _matching_title(full_title)
        artist_score = fuzz.token_set_ratio(
            artist_key, normalise_artist(", ".join(candidate.artists), duos=duos)
        )
        # Some catalogues replace a featured singer with the remixer in their artist
        # list. Once the exact version agrees, do not let that additional remixer
        # credit obscure the original artist match. Never use the remixer alone.
        remixers = {
            normalise_artist(name, duos=duos)
            for credit, _ in extract_title_credits(full_title)
            for name in safe_split_artists(credit, duos=duos)
        }
        original_artists = [
            name for name in candidate.artists if normalise_artist(name, duos=duos) not in remixers
        ]
        if original_artists and len(original_artists) < len(candidate.artists):
            artist_score = max(
                artist_score,
                fuzz.token_set_ratio(
                    artist_key, normalise_artist(", ".join(original_artists), duos=duos)
                ),
            )
        # Token sets can turn a shared first name or a featured singer into an artist
        # match. Require comparable complete primary names as well as aggregate credits.
        name_score = max(
            (
                fuzz.ratio(target_name, normalise_artist(name, duos=duos))
                for target_name in primary_names
                for credit in original_artists or candidate.artists
                for name in safe_split_artists(credit, duos=duos)
                if name.strip()
            ),
            default=0,
        )
        artist_score = min(artist_score, name_score)
        title_score = fuzz.ratio(target, key)
        score = int(min(artist_score, title_score))
        if best is None or score > best[1]:
            best = (candidate, score)
    return best


def complete_catalogue_match(candidate: Candidate, artist: str, title: str) -> bool:
    """An exact version with all original artist credits, safe to stop query fallback early."""
    match = best_match([candidate], artist, title)
    if not match or match[1] != 100:
        return False
    remixers = {
        normalise_artist(name)
        for credit, _ in extract_title_credits(f"{candidate.title} - {candidate.version}")
        for name in safe_split_artists(credit)
    }
    originals = {
        normalise_artist(name)
        for credit in candidate.artists
        for name in safe_split_artists(credit)
        if normalise_artist(name) not in remixers
    }
    # A caller preserving duos must still see later, complete collaborations.
    return {normalise_artist(name) for name in safe_split_artists(artist)} <= originals

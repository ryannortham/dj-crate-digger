"""Taste and evidence cards: the only text the judge sees."""

from __future__ import annotations

import json
import sqlite3

from crate_digger.judging.questions import PREFERENCE_GUIDANCE
from crate_digger.ranking.corpus import Corpus

ASSESSMENT_VERSION = "bounded-popularity-evidence-v1"


def taste_card(
    conn: sqlite3.Connection,
    corpus: Corpus,
    exclude_track_id: int | None = None,
    artists: int = 25,
    recent: int = 15,
    examples: int = 10,
) -> str:
    """Describe the owner's taste, leaving out the track being judged."""
    excluded = corpus.identity.representative.get(exclude_track_id)
    scores, additions = {}, []
    for representative, members in corpus.identity.groups.items():
        if representative == excluded:
            continue
        owned = [corpus.tracks[t] for t in members if corpus.tracks[t]["owned"]]
        if not owned:
            continue
        score = (
            1 + max(t["play_count"] for t in owned) * 0.25 + max(t["rating"] for t in owned) * 0.2
        )
        for person in {p for t in owned for p, role in corpus.credits[t["id"]] if role == "artist"}:
            scores[person] = scores.get(person, 0) + score
        dated = [t for t in owned if t["date_added"] is not None]
        if dated:
            additions.append(max(dated, key=lambda t: (t["date_added"], t["id"])))
    top = [
        {"name": corpus.people[p]}
        for p in sorted(scores, key=lambda p: (-scores[p], corpus.people[p]))[:artists]
    ]
    additions = sorted(additions, key=lambda t: (t["date_added"], t["id"]), reverse=True)[:recent]

    def reviewed(verdict: str) -> list[str]:
        rows = list(
            conn.execute("SELECT * FROM taste_reviews ORDER BY reviewed_at DESC, track_id DESC")
        )
        labels, _ = corpus.identity.reviews(rows)
        seen, result = set(), []
        excluded = corpus.identity.representative.get(exclude_track_id)
        for row in rows:
            representative = corpus.identity.representative[row["track_id"]]
            if (
                representative == excluded
                or representative in seen
                or labels.get(representative) != verdict
            ):
                continue
            seen.add(representative)
            track = corpus.tracks[row["track_id"]]
            result.append(f"{track['artist']} - {track['title']}")
        return result[:examples]

    # Producer and DJ preferences stay out: they apply once, as visible score adjustments.
    sections = [
        ("Core collection artists", [row["name"] for row in top]),
        ("Recent additions", [f"{row['artist']} - {row['title']}" for row in additions]),
        ("Liked recommendations", reviewed("up")),
        ("Avoid tracks like these", reviewed("down")),
    ]
    lines = [f"Owner notes: {corpus.settings.notes.strip() or 'none'}"]
    for heading, items in sections:
        lines.append(f"{heading}: " + ("; ".join(items) if items else "none"))
    if corpus.settings.more_of or corpus.settings.less_of:
        lines.extend(
            [
                PREFERENCE_GUIDANCE,
                "Music preferences: "
                + json.dumps(
                    {"more_of": corpus.settings.more_of, "less_of": corpus.settings.less_of},
                    ensure_ascii=False,
                ),
            ]
        )
    return "\n".join(lines)


def evidence_card(
    corpus: Corpus,
    track_id: int,
    *,
    complete: bool = False,
    include_popularity: bool = True,
) -> str | None:
    """Describe a track through verifiable evidence; None when there is too little."""
    facts = corpus.facts(track_id, limit=None if complete else 10)
    if not facts["sets"] and not facts["charts"] and not facts["metadata"]:
        return None
    credits = "; ".join(f"{credit['name']} ({credit['role']})" for credit in facts["credits"])
    signals = [
        f"{signal.card_label}: {'unknown' if value is None else value}"
        for signal in corpus.signals
        if include_popularity or not signal.feature.startswith("popularity")
        for value in [corpus.signal(track_id, signal)]
    ]
    lines = [
        f"Track: {facts['artist']} - {facts['title']}",
        f"Credits: {credits or 'unknown'}",
        f"Played in {facts['sets']} fetched sets by {facts['dj_count']} DJs",
        *signals,
        *(
            [f"Listed in {facts['chart_count']} charts and playlists: {'; '.join(facts['charts'])}"]
            if facts["charts"]
            else []
        ),
        f"DJs: {'; '.join(facts['djs']) or 'none'}",
        f"Events and venues: {'; '.join(facts['events']) or 'none'}",
        f"Set genres: {'; '.join(facts['genres']) or 'unknown'}",
        f"Owned tracks played in the same sets: {'; '.join(facts['co_played_owned']) or 'none'}",
    ]
    if facts["metadata"]:
        lines.append(
            "Metadata: " + "; ".join(f"{key} {value}" for key, value in facts["metadata"].items())
        )
    if complete:
        lines.insert(0, f"recording_id: {track_id}")
        lines.append(
            "Evidence coverage: all stored candidate facts; no item truncation."
            if include_popularity
            else "Evidence coverage: global popularity is scored separately; other stored "
            "candidate facts are untruncated."
        )
    return "\n".join(lines)


def assessment_card(corpus: Corpus, track_id: int, *, complete: bool = False) -> str | None:
    """Judge evidence excludes global popularity, which ranking learns and bounds separately.

    Use for fit and intent so none can reintroduce reported popularity into the score.
    Factual cards and stored source observations retain the original values and labels.
    """
    return evidence_card(corpus, track_id, complete=complete, include_popularity=False)

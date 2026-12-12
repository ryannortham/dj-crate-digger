"""Taste and evidence cards: the only text the judge sees."""

from __future__ import annotations

from crate_digger.ranking.corpus import Corpus

ASSESSMENT_VERSION = "bounded-popularity-evidence-v1"


def evidence_card(
    corpus: Corpus,
    track_id: int,
    *,
    complete: bool = False,
    include_popularity: bool = True,
) -> str | None:
    """Describe a track through verifiable evidence; None when there is too little."""
    facts = corpus.facts(track_id, limit=None if complete else 10, card_only=True)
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

"""Taste and evidence cards: the only text the judge sees."""

from __future__ import annotations

import sqlite3

from crate_digger.ranking.corpus import Corpus


def taste_card(
    conn: sqlite3.Connection,
    corpus: Corpus,
    exclude_track_id: int | None = None,
    artists: int = 25,
    recent: int = 15,
    examples: int = 10,
) -> str:
    """Describe the owner's taste, leaving out the track being judged."""
    top = conn.execute(
        """
        SELECT p.name, COUNT(*) AS tracks, SUM(t.play_count) AS plays FROM track_credits tc
        JOIN tracks t ON t.id = tc.track_id AND t.owned = 1
        JOIN people p ON p.id = tc.person_id
        WHERE tc.role = 'artist' AND t.id != COALESCE(?, -1)
        GROUP BY p.id ORDER BY SUM(1 + t.play_count * 0.25 + t.rating * 0.2) DESC, p.name
        LIMIT ?
        """,
        (exclude_track_id, artists),
    ).fetchall()
    additions = conn.execute(
        """
        SELECT artist, title FROM tracks WHERE owned = 1 AND date_added IS NOT NULL
        AND id != COALESCE(?, -1) ORDER BY date_added DESC, id DESC LIMIT ?
        """,
        (exclude_track_id, recent),
    ).fetchall()

    def reviewed(verdict: str) -> list[str]:
        rows = conn.execute(
            """
            SELECT t.artist, t.title FROM taste_reviews r JOIN tracks t ON t.id = r.track_id
            WHERE r.verdict = ? AND r.track_id != COALESCE(?, -1)
            ORDER BY r.reviewed_at DESC, r.track_id DESC LIMIT ?
            """,
            (verdict, exclude_track_id, examples),
        ).fetchall()
        return [f"{row['artist']} - {row['title']}" for row in rows]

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
    return "\n".join(lines)


def evidence_card(corpus: Corpus, track_id: int) -> str | None:
    """Describe a track through verifiable evidence; None when there is too little."""
    facts = corpus.facts(track_id)
    if not facts["sets"] and not facts["charts"] and not facts["metadata"]:
        return None
    credits = "; ".join(f"{credit['name']} ({credit['role']})" for credit in facts["credits"])
    signals = [
        f"{signal.card_label}: {'unknown' if value is None else value}"
        for signal in corpus.signals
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
    return "\n".join(lines)

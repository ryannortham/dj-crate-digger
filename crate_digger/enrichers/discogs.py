import time
from collections.abc import Callable
from typing import Any

import discogs_client

from crate_digger.config import DiscogsConfig
from crate_digger.db import Database

PREFERRED_GENRES = [
    "Tech House",
    "Bass House",
    "Techno",
    "Drum & Bass",
    "House",
    "Deep House",
    "Progressive House",
    "Garage",
    "Trance",
    "Psytrance",
    "Dubstep",
    "Breaks",
    "Dance",
    "Electronic",
]

GENRE_MAPPING = {
    "tech house": "Tech House",
    "bassline": "Bass House",
    "bass music": "Bass House",
    "techno": "Techno",
    "acid": "Techno",
    "minimal": "Techno",
    "drum n bass": "Drum & Bass",
    "jungle": "Drum & Bass",
    "house": "House",
    "french house": "House",
    "electro house": "House",
    "euro house": "House",
    "hard house": "House",
    "deep house": "Deep House",
    "progressive house": "Progressive House",
    "uk garage": "Garage",
    "garage house": "Garage",
    "speed garage": "Garage",
    "trance": "Trance",
    "progressive trance": "Trance",
    "tech trance": "Trance",
    "hard trance": "Trance",
    "psy-trance": "Psytrance",
    "dubstep": "Dubstep",
    "breakbeat": "Breaks",
    "breaks": "Breaks",
    "disco": "Dance",
    "dance-pop": "Dance",
    "synth-pop": "Dance",
    "hyperpop": "Dance",
    "electro": "Electronic",
    "downtempo": "Electronic",
}


class DiscogsEnricher:
    def __init__(self, config: DiscogsConfig, db: Database):
        self.config = config
        self.db = db
        self._client: Any = None

        token = self.config.user_token
        if self.config.enabled and token:
            self._client = discogs_client.Client("dj-crate-digger/1.0", user_token=token)

    def is_configured(self) -> bool:
        return self._client is not None

    def pick_genre(self, discogs_genres: list[str], discogs_styles: list[str]) -> str | None:
        mapped = []
        for style in discogs_styles:
            preferred = GENRE_MAPPING.get(style.lower())
            if preferred:
                mapped.append(preferred)

        if not mapped:
            return None

        for genre in PREFERRED_GENRES:
            if genre in mapped:
                return genre

        return mapped[0]

    def _get_unresolved_tracks(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            # We want candidate_tracks that have NO genre set AND have been recommended by the LLM (approved = 1).
            # Library tracks (owned) and feedback events (dismissed) represent tracks that
            # don't need recommendation, so we avoid spending Discogs rate limits on them.
            rows = conn.execute("""
                SELECT c.id, c.artist, c.title
                FROM candidate_tracks c
                JOIN evaluations e ON e.candidate_id = c.id
                LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                LEFT JOIN candidate_reviews r ON r.candidate_id = c.id AND r.state != 'pending'
                WHERE c.genre IS NULL 
                  AND e.approved = 1
                  AND l.id IS NULL 
                  AND r.candidate_id IS NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM entity_role_overrides ero
                      WHERE ero.preference = 'block' AND (
                          (ero.role = 'producer' AND EXISTS (
                              SELECT 1 FROM candidate_producer_credits cpc
                              WHERE cpc.candidate_id = c.id AND cpc.entity_id = ero.entity_id
                          )) OR
                          (ero.role = 'selector' AND EXISTS (
                              SELECT 1 FROM candidate_evidence ce
                              JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id
                              WHERE ce.candidate_id = c.id AND ss.entity_id = ero.entity_id
                          ))
                      )
                  )
                  AND LOWER(TRIM(c.title)) != 'id'
            """).fetchall()
            return [dict(r) for r in rows]

    def save_genre(self, candidate_id: int, genre: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE candidate_tracks SET genre = ?, updated_at = datetime('now') WHERE id = ?",
                (genre, candidate_id),
            )

    def enrich_batch(self, progress: Callable[[int, int, str, str], None] | None = None) -> int:
        if not self._client:
            return 0

        tracks = self._get_unresolved_tracks()
        if not tracks:
            return 0

        total = len(tracks)
        enriched = 0

        for i, track in enumerate(tracks, 1):
            artist = track["artist"]
            title = track["title"]
            query = f"{artist} {title}"

            if progress:
                progress(i, total, "enriching", query)

            try:
                results = self._client.search(query, type="release")

                genre = None
                for release in list(results)[:5]:
                    genres = release.genres or []
                    styles = release.styles or []

                    if "Electronic" not in genres:
                        continue

                    if not styles:
                        continue

                    genre = self.pick_genre(genres, styles)
                    if genre:
                        break

                if genre:
                    self.save_genre(track["id"], genre)
                    enriched += 1
                else:
                    # Mark as unresolvable by setting genre to an empty string instead of NULL
                    self.save_genre(track["id"], "")

            except Exception as e:
                # E.g. Rate limit or HTTP Error
                if "429" in str(e):
                    if progress:
                        progress(i, total, "rate_limited", "Sleeping...")
                    time.sleep(60)
                else:
                    print(f"Discogs error: {e}")

            time.sleep(1.5)

        return enriched

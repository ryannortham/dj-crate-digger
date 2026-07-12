import sqlite3
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from crate_digger.db.base import BaseRepository
from crate_digger.models import LibraryTrack, RekordboxTrack
from crate_digger.normalise import canonical_key
from crate_digger.rekordbox import canonical_rekordbox_artist, split_rekordbox_artists
from crate_digger.scoring import calculate_artist_scores
from crate_digger.taste import AnchorCandidate, plan_anchors
from crate_digger.track_utils import (
    AffinityArtist,
)

if TYPE_CHECKING:
    pass


class LibraryRepository(BaseRepository):
    def upsert_library_tracks(self, tracks: list[LibraryTrack]) -> None:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO library_tracks (
                    artist, title, album_artist, year, genre, path, mtime, size,
                    canonical_artist, canonical_title, canonical_key, scanned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    artist=excluded.artist,
                    title=excluded.title,
                    album_artist=excluded.album_artist,
                    year=excluded.year,
                    genre=excluded.genre,
                    mtime=excluded.mtime,
                    size=excluded.size,
                    canonical_artist=excluded.canonical_artist,
                    canonical_title=excluded.canonical_title,
                    canonical_key=excluded.canonical_key,
                    scanned_at=excluded.scanned_at
                """,
                [
                    (
                        t.artist,
                        t.title,
                        t.album_artist,
                        t.year,
                        t.genre,
                        t.path,
                        t.mtime,
                        t.size,
                        t.canonical_artist,
                        t.canonical_title,
                        t.canonical_key,
                        now,
                    )
                    for t in tracks
                ],
            )
            conn.execute("DELETE FROM anchor_artists")
            conn.execute(
                """
                INSERT INTO anchor_artists (
                    canonical_artist, display_artist, track_count, updated_at
                )
                SELECT canonical_artist, MIN(artist), COUNT(*), ?
                FROM library_tracks
                GROUP BY canonical_artist
                """,
                (now,),
            )

    def get_artist_priority(self, artist: str) -> float:
        from crate_digger.rekordbox import canonical_rekordbox_artist

        canonical = canonical_rekordbox_artist(artist)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT priority_score FROM artist_scores WHERE canonical_artist = ?",
                (canonical,),
            ).fetchone()
            return float(row["priority_score"]) if row else 0.0

    def top_affinity_artists(self, limit: int = 200) -> list[AffinityArtist]:
        with self.connect() as conn:
            return [
                AffinityArtist(
                    artist=row["display_artist"],
                    canonical_artist=row["canonical_artist"],
                    priority_score=float(row["priority_score"]),
                )
                for row in conn.execute(
                    """
                    SELECT canonical_artist, display_artist, priority_score
                    FROM artist_scores
                    ORDER BY priority_score DESC, track_count DESC, total_plays DESC,
                             display_artist
                    LIMIT ?
                    """,
                    (limit,),
                )
            ]

    def top_affinity_artist_rows(self, limit: int) -> list[dict[str, object]]:
        with self.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT display_artist AS artist, priority_score, track_count,
                           total_plays AS plays, rated_tracks AS rated, newest_added AS last_added
                    FROM artist_scores
                    ORDER BY priority_score DESC, track_count DESC, total_plays DESC,
                             display_artist
                    LIMIT ?
                    """,
                    (limit,),
                )
            ]

    def top_played_track_rows(self, limit: int) -> list[dict[str, object]]:
        with self.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT artist, title, play_count AS plays, rating, genre, date_added
                    FROM rekordbox_tracks
                    WHERE play_count > 0 OR rating > 0
                    ORDER BY play_count DESC, rating DESC, date_added DESC, artist, title
                    LIMIT ?
                    """,
                    (limit,),
                )
            ]

    def anchor_artists(self, limit: int | None = None) -> list[str]:
        sql = """
            SELECT display_artist
            FROM artist_scores
            WHERE in_recent_window = 1
            ORDER BY priority_score DESC, track_count DESC, total_plays DESC,
                     rated_tracks DESC, newest_added DESC, display_artist
        """
        params: tuple[int, ...] = ()
        if limit:
            sql += " LIMIT ?"
            params = (limit,)
        with self.connect() as conn:
            rows = [row["display_artist"] for row in conn.execute(sql, params)]
            if rows:
                return rows
            fallback_sql = """
                SELECT display_artist
                FROM anchor_artists
                ORDER BY track_count DESC, display_artist
            """
            if limit:
                fallback_sql += " LIMIT ?"
            return [row["display_artist"] for row in conn.execute(fallback_sql, params)]

    def eligible_anchor_artists(
        self,
        source: str,
        cooldowns: dict[str, int],
        limit: int | None = None,
        backfill_cap: int = 0,
        respect_cooldown: bool = True,
        min_priority_score: float = 0.0,
        familiarity: int = 50,
        selector_trust: int = 50,
    ) -> tuple[list[str], int]:
        return self._get_eligible_with_priority(
            source,
            cooldowns,
            limit,
            backfill_cap,
            respect_cooldown,
            min_priority_score,
            familiarity,
            selector_trust,
        )

    def anchor_candidates(self) -> list[AnchorCandidate]:
        with self.connect() as conn:
            producers = [
                AnchorCandidate(
                    name=row["display_artist"],
                    canonical_name=row["canonical_name"],
                    entity_type=row["entity_type"],
                    base_score=float(row["priority_score"]),
                    in_recent_window=bool(row["in_recent_window"]),
                    last_seen=row["last_seen"],
                    is_uncalibrated=bool(row["is_uncalibrated"]),
                    reason=str(row["reason"]),
                )
                for row in conn.execute(
                    """
                    SELECT a.display_artist, a.canonical_artist AS canonical_name, a.in_recent_window,
                           'producer' AS entity_type,
                           a.priority_score + CASE ero.preference
                               WHEN 'less' THEN -15 WHEN 'more' THEN 15 WHEN 'favorite' THEN 35 ELSE 0 END AS priority_score,
                           a.newest_added AS last_seen, 0 AS is_uncalibrated,
                           'In your Rekordbox collection' AS reason
                    FROM artist_scores a
                    LEFT JOIN entities e ON e.canonical_name = a.canonical_artist
                    LEFT JOIN entity_role_overrides ero ON ero.entity_id = e.id AND ero.role = 'producer'
                    WHERE COALESCE(ero.preference, '') != 'block'
                    """
                )
            ]
            selectors = [
                AnchorCandidate(
                    name=row["name"],
                    canonical_name=row["canonical_name"],
                    entity_type="selector",
                    base_score=float(row["priority_score"]),
                    in_recent_window=True,
                    last_seen=row["last_seen"],
                    is_uncalibrated=not bool(row["adopted"]),
                    reason=str(row["reason"]),
                )
                for row in conn.execute(
                    """
                    WITH selector_adoptions AS (
                        SELECT ds.entity_id, m.candidate_id,
                               MAX(MIN(r.play_count, 10) + r.rating * 5) AS engagement
                        FROM discovery_selectors ds
                        JOIN discoveries d ON d.id = ds.discovery_id
                        JOIN candidate_collection_matches m ON m.candidate_id = d.candidate_id
                        JOIN rekordbox_tracks r ON r.canonical_key = m.canonical_key
                        GROUP BY ds.entity_id, m.candidate_id
                    ), selector_engagement AS (
                        SELECT entity_id, COUNT(*) AS adopted, SUM(engagement) AS engagement
                        FROM selector_adoptions
                        GROUP BY entity_id
                    )
                    SELECT e.name, e.canonical_name, MAX(d.discovered_at) AS last_seen,
                             COALESCE(se.adopted, 0) AS adopted,
                             COALESCE(se.engagement, 0) AS engagement,
                            COALESCE(collection.lifetime_track_count, 0) AS direct_tracks,
                            MIN(COALESCE(collection.lifetime_total_plays, 0), 10)
                              + COALESCE(collection.lifetime_rated_tracks, 0) * 5 AS direct_engagement,
                           COUNT(DISTINCT CASE WHEN f.direction = 1 THEN d.candidate_id END) AS saved_connections,
                           COALESCE(ero.preference, 'default') AS preference,
                             COALESCE(se.adopted, 0) * 40
                              + MIN(COALESCE(se.engagement, 0), 40)
                              + MIN(COALESCE(collection.lifetime_total_plays, 0), 10)
                              + COALESCE(collection.lifetime_rated_tracks, 0) * 5
                             + COUNT(DISTINCT CASE WHEN f.direction = 1 THEN d.candidate_id END) * 12
                             + CASE ero.preference WHEN 'more' THEN 20 WHEN 'favorite' THEN 40 ELSE 0 END AS priority_score,
                           CASE
                               WHEN COALESCE(se.adopted, 0) > 0 AND COALESCE(se.engagement, 0) >= 5 THEN 'Your adopted discoveries are played or rated'
                               WHEN COALESCE(se.adopted, 0) > 0 THEN 'Prior discoveries reached your collection'
                              WHEN COALESCE(collection.lifetime_track_count, 0) > 0 THEN 'You play this selector in Rekordbox'
                             WHEN COUNT(DISTINCT CASE WHEN f.direction = 1 THEN d.candidate_id END) > 0 THEN 'Played tracks you saved from earlier digs'
                             ELSE 'You explicitly chose this selector'
                           END AS reason
                    FROM entities e
                    JOIN entity_roles er ON er.entity_id = e.id AND er.role = 'selector'
                    JOIN discovery_selectors ds ON ds.entity_id = e.id
                    JOIN discoveries d ON d.id = ds.discovery_id
                    LEFT JOIN selector_engagement se ON se.entity_id = e.id
                    LEFT JOIN artist_scores collection ON collection.canonical_artist = e.canonical_name
                    LEFT JOIN feedback_events f ON f.candidate_id = d.candidate_id
                    LEFT JOIN entity_role_overrides ero ON ero.entity_id = e.id AND ero.role = 'selector'
                    WHERE COALESCE(ero.preference, '') != 'block'
                    GROUP BY e.id, e.name, e.canonical_name, ero.preference
                    HAVING adopted > 0 OR direct_tracks > 0 OR saved_connections > 0
                        OR preference IN ('more', 'favorite')
                    """
                )
            ]
        producer_names = {candidate.canonical_name for candidate in producers}
        # A source search is by name, so dual-role entities must not consume two slots.
        return producers + [
            candidate for candidate in selectors if candidate.canonical_name not in producer_names
        ]

    def _get_eligible_with_priority(
        self,
        source: str,
        cooldowns: dict[str, int],
        limit: int | None,
        backfill_cap: int,
        respect_cooldown: bool,
        min_priority_score: float,
        familiarity: int = 50,
        selector_trust: int = 50,
    ) -> tuple[list[str], int]:
        candidates = self.anchor_candidates()
        with self.connect() as conn:
            checks = {
                row["canonical_artist"]: row
                for row in conn.execute(
                    """
                    SELECT canonical_artist, checked_at, outcome
                    FROM anchor_search_checks
                    WHERE source = ?
                    """,
                    (source,),
                )
            }

        now = datetime.now(UTC)

        available_anchors: list[str] = []
        available_backfill: list[str] = []
        cooled_down = 0

        # Apply cooldowns across the ranked collection before taking the search budget. Otherwise a
        # cooldowned top-ten source can leave a dig empty even when lower-ranked collection sources exist.
        planned = plan_anchors(candidates, familiarity, selector_trust, limit=None)
        for anchor in planned:
            cand = anchor.candidate
            # Apply priority threshold filter
            if anchor.kind == "proven" and anchor.score < min_priority_score:
                continue

            check = checks.get(cand.canonical_name)
            if (
                respect_cooldown
                and check
                and self._anchor_check_is_cooled_down(check, now, cooldowns)
            ):
                cooled_down += 1
                continue

            if cand.in_recent_window:
                available_anchors.append(cand.name)
            else:
                available_backfill.append(cand.name)

        if limit is None:
            return available_anchors + available_backfill, cooled_down

        final_list = list(available_anchors[:limit])
        needed = limit - len(final_list)
        if needed > 0 and backfill_cap > 0:
            final_list.extend(available_backfill[: min(needed, backfill_cap)])

        return final_list, cooled_down

    @staticmethod
    def _anchor_check_is_cooled_down(
        check: sqlite3.Row, now: datetime, cooldowns: dict[str, int]
    ) -> bool:
        checked_at = datetime.fromisoformat(check["checked_at"])
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=UTC)
        outcome = str(check["outcome"])
        hours = cooldowns.get(outcome, cooldowns.get("empty", 72))
        if hours <= 0:
            return False
        return now - checked_at < timedelta(hours=hours)

    def save_anchor_search_checks(self, source: str, checks: list[dict[str, object]]) -> None:
        checked_at = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO anchor_search_checks (
                    source, canonical_artist, display_artist, checked_at, outcome,
                    new_sets_loaded, known_sets_skipped, old_sets_skipped,
                    undated_sets_skipped, message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, canonical_artist) DO UPDATE SET
                    display_artist=excluded.display_artist,
                    checked_at=excluded.checked_at,
                    outcome=excluded.outcome,
                    new_sets_loaded=excluded.new_sets_loaded,
                    known_sets_skipped=excluded.known_sets_skipped,
                    old_sets_skipped=excluded.old_sets_skipped,
                    undated_sets_skipped=excluded.undated_sets_skipped,
                    message=excluded.message
                """,
                [
                    (
                        source,
                        canonical_key(str(check["artist"]), "")[0],
                        str(check["artist"]),
                        checked_at,
                        str(check["outcome"]),
                        int(check.get("loaded", 0)),
                        int(check.get("known", 0)),
                        int(check.get("old", 0)),
                        int(check.get("undated", 0)),
                        str(check.get("message") or ""),
                    )
                    for check in checks
                ],
            )

    def anchor_search_check_rows(
        self, source: str = "1001tracklists", limit: int = 30
    ) -> list[dict[str, object]]:
        with self.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT display_artist AS artist, checked_at, outcome,
                           new_sets_loaded, known_sets_skipped, old_sets_skipped,
                           undated_sets_skipped, message
                    FROM anchor_search_checks
                    WHERE source = ?
                    ORDER BY checked_at DESC, display_artist
                    LIMIT ?
                    """,
                    (source, limit),
                )
            ]

    def upsert_rekordbox_tracks(
        self,
        tracks: list[RekordboxTrack],
        recent_track_window: int = 100,
        weights: dict[str, float] | None = None,
        caps: dict[str, int] | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        weights = weights or {
            "track_count": 55.0,
            "play_count": 25.0,
            "rating": 10.0,
            "lifetime": 10.0,
            "recency": 0.0,
        }
        caps = caps or {"track_count": 10, "play_count": 20, "rated_tracks": 3}
        recent_tracks = sorted(
            tracks,
            key=lambda track: (track.date_added or "", track.year or 0, track.artist, track.title),
            reverse=True,
        )[:recent_track_window]
        recent_artists: set[str] = set()
        for track in recent_tracks:
            for artist in split_rekordbox_artists(track.artist):
                canonical_artist = canonical_rekordbox_artist(artist)
                if canonical_artist:
                    recent_artists.add(canonical_artist)
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO rekordbox_imports (imported_at, track_count) VALUES (?, ?)",
                (now, len(tracks)),
            )
            import_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
            conn.execute("DELETE FROM rekordbox_tracks")
            conn.executemany(
                """
                INSERT INTO rekordbox_tracks (
                    track_id, artist, title, genre, year, bpm, date_added, play_count,
                    rating, key, comments, location, canonical_artist, canonical_title,
                    canonical_key, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        track.track_id,
                        track.artist,
                        track.title,
                        track.genre,
                        track.year,
                        track.bpm,
                        track.date_added,
                        track.play_count,
                        track.rating,
                        track.key,
                        track.comments,
                        track.location,
                        track.canonical_artist,
                        track.canonical_title,
                        track.canonical_key,
                        now,
                    )
                    for track in tracks
                ],
            )
            # Collection adoption is the ground truth for discovery quality. Only exact matches whose
            # Rekordbox addition happened after first discovery are recorded automatically.
            conn.execute(
                """
                INSERT INTO candidate_collection_matches (
                    candidate_id, rekordbox_track_id, canonical_key, match_method, confidence,
                    adopted_at, import_id
                )
                SELECT c.id, r.track_id, r.canonical_key, 'exact', 1.0,
                       COALESCE(r.date_added, r.imported_at), ?
                FROM candidate_tracks c
                JOIN rekordbox_tracks r ON r.canonical_key = c.canonical_key
                WHERE COALESCE(r.date_added, r.imported_at) >= (
                    SELECT MIN(d.discovered_at) FROM discoveries d WHERE d.candidate_id = c.id
                )
                ON CONFLICT(candidate_id) DO UPDATE SET
                    rekordbox_track_id=excluded.rekordbox_track_id,
                    canonical_key=excluded.canonical_key,
                    match_method=excluded.match_method,
                    confidence=excluded.confidence,
                    adopted_at=MIN(candidate_collection_matches.adopted_at, excluded.adopted_at),
                    import_id=excluded.import_id
                """,
                (import_id,),
            )
            conn.execute("DELETE FROM artist_scores")
            scores = calculate_artist_scores(tracks, recent_track_window, weights, caps)
            conn.executemany(
                """
                INSERT INTO artist_scores (
                    canonical_artist, display_artist, track_count, newest_added,
                    newest_year, total_plays, rated_tracks, lifetime_track_count,
                    lifetime_total_plays, lifetime_rated_tracks, priority_score,
                    in_recent_window, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        score["canonical_artist"],
                        str(score["display_artist"]),
                        int(score["track_count"]),
                        score["newest_added"],
                        score["newest_year"],
                        int(score["total_plays"]),
                        int(score["rated_tracks"]),
                        int(score["lifetime_track_count"]),
                        int(score["lifetime_total_plays"]),
                        int(score["lifetime_rated_tracks"]),
                        float(score["priority_score"]),
                        int(bool(score["in_recent_window"])),
                        now,
                    )
                    for score in scores
                ],
            )
            
            # Sync Selector scores based on collection priority and feedback
            conn.execute("DELETE FROM selector_scores")
            conn.execute(
                """
                INSERT INTO selector_scores (
                    canonical_selector, display_selector, approved_tracks, priority_score, updated_at
                )
                SELECT 
                    e.canonical_name, 
                    MAX(e.name), 
                    COALESCE(SUM(CASE WHEN f.direction > 0 THEN f.direction ELSE 0 END), 0) as approved_tracks,
                    -- Cap at 100. Base is their producer score in your library + feedback bonus
                    MIN(
                        COALESCE(a.priority_score, 0) + 
                        (COALESCE(SUM(CASE WHEN f.direction > 0 THEN f.direction ELSE 0 END), 0) / 20.0) * 100.0, 
                        100.0
                    ) as priority_score,
                    ? as updated_at
                FROM entities e
                JOIN discovery_selectors ds ON e.id = ds.entity_id
                LEFT JOIN discoveries d ON ds.discovery_id = d.id
                LEFT JOIN feedback_events f ON d.candidate_id = f.candidate_id
                LEFT JOIN artist_scores a ON e.canonical_name = a.canonical_artist
                GROUP BY e.canonical_name
                HAVING priority_score > 0
                """,
                (now,)
            )

    def rekordbox_summary(self) -> dict[str, int]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS tracks,
                    COUNT(DISTINCT canonical_artist) AS canonical_artists,
                    SUM(CASE WHEN play_count > 0 THEN 1 ELSE 0 END) AS played_tracks,
                    SUM(CASE WHEN rating > 0 THEN 1 ELSE 0 END) AS rated_tracks,
                    SUM(CASE WHEN date_added IS NOT NULL THEN 1 ELSE 0 END) AS dated_tracks
                FROM rekordbox_tracks
                """
            ).fetchone()
            return {key: value or 0 for key, value in dict(row).items()}

    def artist_priority_rows(self, limit: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT display_artist, priority_score, track_count, newest_added,
                           newest_year, total_plays, rated_tracks
                    FROM artist_scores
                    WHERE in_recent_window = 1
                    ORDER BY priority_score DESC, track_count DESC, total_plays DESC,
                             rated_tracks DESC, newest_added DESC, display_artist
                    LIMIT ?
                    """,
                    (limit,),
                )
            )

    def rekordbox_track_rows(self, sort: str, limit: int) -> list[sqlite3.Row]:
        from crate_digger.enums import TrackSortEnum

        order_by = {
            TrackSortEnum.DATE_ADDED.value: "date_added DESC, year DESC, artist, title",
            TrackSortEnum.YEAR.value: "year DESC, date_added DESC, artist, title",
            TrackSortEnum.PLAYS.value: "play_count DESC, date_added DESC, artist, title",
            TrackSortEnum.ARTIST.value: "artist, title",
        }.get(sort)
        if order_by is None:
            raise ValueError(f"Unsupported sort: {sort}")
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT date_added, year, play_count, rating, artist, title, genre, key
                    FROM rekordbox_tracks
                    ORDER BY {order_by}
                    LIMIT ?
                    """,
                    (limit,),
                )
            )

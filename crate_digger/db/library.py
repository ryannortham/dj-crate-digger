import json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from crate_digger.db.base import BaseRepository
from crate_digger.models import LibraryTrack, RekordboxTrack
from crate_digger.normalise import canonical_key
from crate_digger.recommendation import build_collection_profile
from crate_digger.rekordbox import canonical_rekordbox_artist, split_rekordbox_artists
from crate_digger.scoring import calculate_artist_scores
from crate_digger.taste import AnchorCandidate, plan_discovery_sources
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

    def get_artist_priority(self, artist: str, ensure_projection: bool = True) -> float:
        canonical = canonical_rekordbox_artist(artist)
        with self.connect() as conn:
            if ensure_projection:
                self.db.evidence.ensure_projections(conn)
            row = conn.execute(
                """
                SELECT re.score AS priority_score
                FROM entities e
                JOIN entity_role_evidence re ON re.entity_id = e.id AND re.role = 'producer'
                WHERE e.canonical_name = ?
                """,
                (canonical,),
            ).fetchone()
            return float(row["priority_score"]) if row else 0.0

    def top_affinity_artists(
        self, limit: int = 200, ensure_projection: bool = True
    ) -> list[AffinityArtist]:
        with self.connect() as conn:
            if ensure_projection:
                self.db.evidence.ensure_projections(conn)
            return [
                AffinityArtist(
                    artist=row["display_artist"],
                    canonical_artist=row["canonical_artist"],
                    priority_score=float(row["priority_score"]),
                )
                for row in conn.execute(
                    """
                    SELECT e.canonical_name AS canonical_artist, e.name AS display_artist,
                           re.score AS priority_score
                    FROM entity_role_evidence re
                    JOIN entities e ON e.id = re.entity_id
                    WHERE re.role = 'producer' AND re.anchor_eligible = 1
                    ORDER BY re.score DESC, e.canonical_name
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
            self.db.evidence.ensure_projections(conn)
            rows = conn.execute(
                """
                SELECT e.name, e.canonical_name, re.role, re.score, re.in_recent_window,
                       re.state, re.evidence_json,
                       COALESCE(ero.preference, 'default') AS preference,
                       CASE WHEN re.role = 'producer' THEN (
                           SELECT COUNT(DISTINCT ce.source_set_id)
                           FROM candidate_producer_credits cpc
                           JOIN candidate_evidence ce ON ce.candidate_id = cpc.candidate_id
                           WHERE cpc.entity_id = re.entity_id
                       ) ELSE 0 END AS distinct_source_sets
                FROM entity_role_evidence re
                JOIN entities e ON e.id = re.entity_id
                LEFT JOIN entity_role_overrides ero
                  ON ero.entity_id = re.entity_id AND ero.role = re.role
                WHERE COALESCE(ero.preference, '') NOT IN ('less', 'block')
                  AND (
                    re.anchor_eligible = 1
                    OR re.role = 'producer'
                    OR re.role = 'selector'
                    OR COALESCE(ero.preference, '') IN ('more', 'favorite')
                  )
                ORDER BY re.role, re.score DESC, e.canonical_name
                """
            ).fetchall()
            candidates = []
            for row in rows:
                evidence = json.loads(row["evidence_json"])
                collection_backed = bool(evidence.get("lifetime_tracks", 0))
                unfamiliar_eligible = bool(
                    row["preference"] in {"more", "favorite"}
                    or evidence.get("positive_latest_reviews", 0)
                    or int(row["distinct_source_sets"]) >= 2
                )
                if row["role"] == "producer" and not collection_backed and not unfamiliar_eligible:
                    continue
                candidates.append(
                    AnchorCandidate(
                        name=row["name"],
                        canonical_name=row["canonical_name"],
                        entity_type=row["role"],
                        base_score=float(row["score"]),
                        in_recent_window=bool(row["in_recent_window"]),
                        last_seen=json.loads(row["evidence_json"]).get("latest_success_at"),
                        is_uncalibrated=row["state"] == "uncalibrated",
                        reason=self._anchor_reason(row["role"], row["state"], row["evidence_json"]),
                        evidence_state=row["state"],
                        evidence={
                            **evidence,
                            "distinct_source_sets": int(row["distinct_source_sets"]),
                        },
                        preference=row["preference"],
                        collection_backed=collection_backed,
                        unfamiliar_eligible=unfamiliar_eligible,
                    )
                )
        # Roles remain independent until the planner has reserved producer and selector slots.
        return candidates

    @staticmethod
    def _anchor_reason(role: str, state: str, evidence_json: str) -> str:
        evidence = json.loads(evidence_json)
        if evidence.get("preference") in {"more", "favorite"}:
            return f"Explicit {role} preference; {state} evidence"
        if role == "producer":
            return (
                f"{state.title()} producer affinity from {evidence['lifetime_tracks']} "
                "credited collection tracks"
            )
        return (
            f"{state.title()} selector from {evidence['distinct_successful_tracks']} "
            "attributable successful tracks"
        )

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
        candidates, cooled_down = self.available_anchor_candidates(
            source, cooldowns, respect_cooldown
        )
        planned = plan_discovery_sources(
            candidates,
            familiarity,
            selector_trust,
            primary_limit=limit if limit is not None else len(candidates),
            backfill_limit=backfill_cap if limit is not None else len(candidates),
            min_priority_score=min_priority_score,
        )
        return [source.name for source in planned], cooled_down

    def available_anchor_candidates(
        self,
        source: str,
        cooldowns: dict[str, int],
        respect_cooldown: bool = True,
    ) -> tuple[list[AnchorCandidate], int]:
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

        available: list[AnchorCandidate] = []
        cooled_down = 0

        # Cooldowns are eligibility, not budget: filter the full pool before planning slots.
        for candidate in candidates:
            check = checks.get(candidate.canonical_name)
            if (
                respect_cooldown
                and check
                and self._anchor_check_is_cooled_down(check, now, cooldowns)
            ):
                cooled_down += 1
                continue
            available.append(
                replace(
                    candidate,
                    last_searched_at=str(check["checked_at"]) if check else None,
                )
            )
        return available, cooled_down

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
                        int(str(check.get("loaded", 0) or 0)),
                        int(str(check.get("known", 0) or 0)),
                        int(str(check.get("old", 0) or 0)),
                        int(str(check.get("undated", 0) or 0)),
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
            profile = build_collection_profile(tracks, generated_at=datetime.fromisoformat(now))
            self.db.recommendations.save_collection_profile(conn, import_id, profile)
            conn.execute("DELETE FROM rekordbox_tracks")
            conn.execute("DELETE FROM collection_producer_credits")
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
            self.db.evidence.record_collection_tracks(
                conn, tracks, now, {track.canonical_key for track in recent_tracks}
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
            adopted_rows = conn.execute(
                """
                SELECT candidate_id, adopted_at
                FROM candidate_collection_matches
                WHERE import_id = ?
                """,
                (import_id,),
            ).fetchall()
            for adopted in adopted_rows:
                self.db.recommendations.link_outcome(
                    conn,
                    int(adopted["candidate_id"]),
                    "adopted",
                    f"adoption:{int(adopted['candidate_id'])}",
                    str(adopted["adopted_at"]),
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

            self.db.evidence.rebuild_projections(
                conn,
                recent_track_window=recent_track_window,
                caps=caps,
                projected_at=now,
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

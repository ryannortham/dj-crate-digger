from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit, urlunsplit

from crate_digger.db.base import BaseRepository
from crate_digger.normalise import ARTIST_SPLIT_RE, clean_token, safe_split_artists
from crate_digger.rekordbox import split_rekordbox_artists
from crate_digger.track_utils import extract_title_credits

if TYPE_CHECKING:
    from crate_digger.models import Discovery, RekordboxTrack


BACKFILL_METHOD = "phase3-backfill"
BACKFILL_VERSION = "1"
PROJECTION_VERSION = "role-evidence-v1"
PRODUCER_ROLE_EFFECTS = {
    "primary": 1.0,
    "collaborator": 0.75,
    "remix": 0.9,
    "edit": 0.7,
    "vip": 0.7,
    "dub": 0.65,
    "rework": 0.65,
    "flip": 0.55,
    "refix": 0.55,
    "bootleg": 0.45,
    "featured": 0.4,
    "incidental": 0.0,
    "unknown": 0.0,
}
PREFERENCE_POINTS = {
    "default": 0.0,
    "block": -100.0,
    "less": -15.0,
    "more": 15.0,
    "favorite": 30.0,
}


def canonical_source_url(url: str) -> str:
    """Canonicalize source identity without resolving or fuzzily matching it."""
    value = url.strip()
    parts = urlsplit(value)
    if not parts.scheme:
        return value.rstrip("/")
    path = parts.path.rstrip("/") or ("/" if parts.netloc else "")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))


class EvidenceRepository(BaseRepository):
    @staticmethod
    def _track_credits(artist: str, title: str) -> list[tuple[str, str]]:
        artists = split_rekordbox_artists(artist)
        credits = [
            (name, "primary" if index == 0 else "collaborator")
            for index, name in enumerate(artists)
        ]
        for credit_artist, credit_type in extract_title_credits(title):
            credits.extend(
                (name.strip(), credit_type)
                for name in safe_split_artists(credit_artist, ARTIST_SPLIT_RE)
                if name.strip()
            )
        return list(dict.fromkeys(credits))

    def _source_set(
        self,
        conn: sqlite3.Connection,
        *,
        source: str,
        source_url: str,
        context: dict[str, Any],
        parser_method: str,
        parser_version: str,
        confidence: float,
        verification_status: str,
        observed_at: str,
    ) -> int:
        canonical_family = clean_token(source) or "unknown"
        conn.execute(
            """
            INSERT INTO source_families (name, canonical_name, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(canonical_name) DO UPDATE SET updated_at=excluded.updated_at
            """,
            (source, canonical_family, observed_at, observed_at),
        )
        family_id = conn.execute(
            "SELECT id FROM source_families WHERE canonical_name = ?", (canonical_family,)
        ).fetchone()["id"]
        context_json = json.dumps(context, sort_keys=True)
        raw_title = context.get("tracklist_title")
        canonical_url = canonical_source_url(source_url)
        conn.execute(
            """
            INSERT INTO source_sets (
                source_family_id, canonical_url, raw_url, raw_title, raw_context_json,
                parser_method, parser_version, confidence, verification_status,
                first_seen_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_family_id, canonical_url) DO UPDATE SET
                raw_url=CASE WHEN excluded.confidence >= source_sets.confidence
                    THEN excluded.raw_url ELSE source_sets.raw_url END,
                raw_title=CASE WHEN excluded.confidence >= source_sets.confidence
                    THEN COALESCE(excluded.raw_title, source_sets.raw_title)
                    ELSE source_sets.raw_title END,
                raw_context_json=CASE WHEN excluded.confidence >= source_sets.confidence
                    THEN excluded.raw_context_json ELSE source_sets.raw_context_json END,
                parser_method=CASE WHEN excluded.confidence >= source_sets.confidence
                    THEN excluded.parser_method ELSE source_sets.parser_method END,
                parser_version=CASE WHEN excluded.confidence >= source_sets.confidence
                    THEN excluded.parser_version ELSE source_sets.parser_version END,
                confidence=MAX(source_sets.confidence, excluded.confidence),
                verification_status=CASE
                    WHEN source_sets.verification_status = 'verified' THEN 'verified'
                    WHEN excluded.confidence >= source_sets.confidence
                    THEN excluded.verification_status ELSE source_sets.verification_status
                END,
                last_seen_at=MAX(source_sets.last_seen_at, excluded.last_seen_at)
            """,
            (
                family_id,
                canonical_url,
                source_url,
                str(raw_title) if raw_title else None,
                context_json,
                parser_method,
                parser_version,
                confidence,
                verification_status,
                observed_at,
                observed_at,
            ),
        )
        return int(
            conn.execute(
                "SELECT id FROM source_sets WHERE source_family_id = ? AND canonical_url = ?",
                (family_id, canonical_url),
            ).fetchone()["id"]
        )

    def record_candidate_discovery(
        self,
        conn: sqlite3.Connection,
        discovery_id: int,
        candidate_id: int,
        discovery: Discovery,
    ) -> int:
        observed_at = discovery.discovered_at.isoformat()
        source_set_id = self._source_set(
            conn,
            source=discovery.source,
            source_url=discovery.source_url,
            context=discovery.context,
            parser_method=discovery.parser_method,
            parser_version=discovery.parser_version,
            confidence=discovery.confidence,
            verification_status=discovery.verification_status,
            observed_at=observed_at,
        )
        context_json = json.dumps(discovery.context, sort_keys=True)
        conn.execute(
            """
            INSERT INTO candidate_evidence (
                discovery_id, candidate_id, source_set_id, raw_artist, raw_title,
                raw_context_json, parser_method, parser_version, confidence,
                verification_status, observed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(discovery_id) DO UPDATE SET
                source_set_id=excluded.source_set_id,
                raw_context_json=excluded.raw_context_json,
                parser_method=excluded.parser_method,
                parser_version=excluded.parser_version,
                confidence=excluded.confidence,
                verification_status=excluded.verification_status
            """,
            (
                discovery_id,
                candidate_id,
                source_set_id,
                discovery.artist,
                discovery.title,
                context_json,
                discovery.parser_method,
                discovery.parser_version,
                discovery.confidence,
                discovery.verification_status,
                observed_at,
            ),
        )
        return source_set_id

    def record_candidate_credit(
        self,
        conn: sqlite3.Connection,
        *,
        candidate_id: int,
        entity_id: int,
        credit_type: str,
        raw_name: str,
        observed_at: str,
        parser_method: str = "candidate-credit-parser",
        parser_version: str = "1",
        confidence: float = 1.0,
        verification_status: str = "parsed",
    ) -> None:
        conn.execute(
            """
            INSERT INTO candidate_producer_credits (
                candidate_id, entity_id, credit_type, raw_name, parser_method,
                parser_version, confidence, verification_status, first_seen_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(candidate_id, entity_id, credit_type) DO UPDATE SET
                raw_name=CASE WHEN excluded.confidence >= candidate_producer_credits.confidence
                    THEN excluded.raw_name ELSE candidate_producer_credits.raw_name END,
                parser_method=CASE WHEN excluded.confidence >= candidate_producer_credits.confidence
                    THEN excluded.parser_method ELSE candidate_producer_credits.parser_method END,
                parser_version=CASE WHEN excluded.confidence >= candidate_producer_credits.confidence
                    THEN excluded.parser_version ELSE candidate_producer_credits.parser_version END,
                verification_status=CASE WHEN excluded.confidence >= candidate_producer_credits.confidence
                    THEN excluded.verification_status ELSE candidate_producer_credits.verification_status END,
                confidence=MAX(candidate_producer_credits.confidence, excluded.confidence),
                last_seen_at=MAX(candidate_producer_credits.last_seen_at, excluded.last_seen_at)
            """,
            (
                candidate_id,
                entity_id,
                credit_type,
                raw_name,
                parser_method,
                parser_version,
                confidence,
                verification_status,
                observed_at,
                observed_at,
            ),
        )

    def record_source_selector(
        self,
        conn: sqlite3.Connection,
        *,
        source_set_id: int,
        entity_id: int,
        raw_name: str,
        observed_at: str,
        parser_method: str = "tracklist-title-selector",
        parser_version: str = "1",
        confidence: float = 0.9,
        verification_status: str = "parsed",
    ) -> None:
        conn.execute(
            """
            INSERT INTO source_selectors (
                source_set_id, entity_id, raw_name, parser_method, parser_version,
                confidence, verification_status, first_seen_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_set_id, entity_id) DO UPDATE SET
                raw_name=CASE WHEN excluded.confidence >= source_selectors.confidence
                    THEN excluded.raw_name ELSE source_selectors.raw_name END,
                parser_method=CASE WHEN excluded.confidence >= source_selectors.confidence
                    THEN excluded.parser_method ELSE source_selectors.parser_method END,
                parser_version=CASE WHEN excluded.confidence >= source_selectors.confidence
                    THEN excluded.parser_version ELSE source_selectors.parser_version END,
                verification_status=CASE WHEN excluded.confidence >= source_selectors.confidence
                    THEN excluded.verification_status ELSE source_selectors.verification_status END,
                confidence=MAX(source_selectors.confidence, excluded.confidence),
                last_seen_at=MAX(source_selectors.last_seen_at, excluded.last_seen_at)
            """,
            (
                source_set_id,
                entity_id,
                raw_name,
                parser_method,
                parser_version,
                confidence,
                verification_status,
                observed_at,
                observed_at,
            ),
        )

    def record_collection_tracks(
        self,
        conn: sqlite3.Connection,
        tracks: list[RekordboxTrack],
        observed_at: str,
        recent_track_keys: set[str] | None = None,
    ) -> None:
        recent_track_keys = recent_track_keys or set()
        for track in tracks:
            for raw_name, credit_type in self._track_credits(track.artist, track.title):
                entity_id = self.db.entities._get_or_create_entity(conn, raw_name)
                if not entity_id:
                    continue
                conn.execute(
                    """
                    INSERT INTO collection_producer_credits (
                        collection_track_key, entity_id, credit_type, raw_name, parser_method,
                        parser_version, confidence, verification_status, in_recent_window,
                        first_seen_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, 'rekordbox-credit-parser', '1', 1.0,
                              'parsed', ?, ?, ?)
                    ON CONFLICT(collection_track_key, entity_id, credit_type) DO UPDATE SET
                        raw_name=excluded.raw_name,
                        parser_method=excluded.parser_method,
                        parser_version=excluded.parser_version,
                        confidence=excluded.confidence,
                        verification_status=excluded.verification_status,
                        in_recent_window=excluded.in_recent_window,
                        last_seen_at=MAX(collection_producer_credits.last_seen_at, excluded.last_seen_at)
                    """,
                    (
                        track.canonical_key,
                        entity_id,
                        credit_type,
                        raw_name,
                        int(track.canonical_key in recent_track_keys),
                        observed_at,
                        observed_at,
                    ),
                )
                self.db.entities._observe_role(conn, entity_id, "producer", "observed", observed_at)

    def ensure_projections(self, conn: sqlite3.Connection) -> None:
        row = conn.execute("SELECT projection_version FROM entity_role_evidence LIMIT 1").fetchone()
        if row is None or row["projection_version"] != PROJECTION_VERSION:
            self.rebuild_projections(conn)

    def rebuild_projections(
        self,
        conn: sqlite3.Connection,
        *,
        recent_track_window: int = 100,
        caps: dict[str, int] | None = None,
        projected_at: str | None = None,
    ) -> None:
        """Rebuild bounded producer affinity and attributable selector trust evidence."""
        caps = caps or {"track_count": 10, "play_count": 20, "rated_tracks": 3}
        projected_at = projected_at or datetime.now(UTC).isoformat()
        conn.execute("DELETE FROM entity_role_evidence")
        preferences = {
            (int(row["entity_id"]), str(row["role"])): str(row["preference"])
            for row in conn.execute("SELECT entity_id, role, preference FROM entity_role_overrides")
        }
        tracks = conn.execute(
            """
            SELECT canonical_key, play_count, rating, date_added, year
            FROM rekordbox_tracks
            ORDER BY COALESCE(date_added, '') DESC, COALESCE(year, 0) DESC,
                     canonical_key
            """
        ).fetchall()
        track_data = {str(row["canonical_key"]): row for row in tracks}
        producer_tracks: dict[int, dict[str, tuple[float, str, bool]]] = defaultdict(dict)
        for row in conn.execute(
            """
            SELECT entity_id, collection_track_key, credit_type, in_recent_window
            FROM collection_producer_credits
            ORDER BY entity_id, collection_track_key, credit_type
            """
        ):
            effect = PRODUCER_ROLE_EFFECTS.get(str(row["credit_type"]), 0.0)
            key = str(row["collection_track_key"])
            current = producer_tracks[int(row["entity_id"])].get(key)
            if current is None or effect > current[0]:
                producer_tracks[int(row["entity_id"])][key] = (
                    effect,
                    str(row["credit_type"]),
                    bool(row["in_recent_window"]),
                )

        producer_outcomes: dict[int, dict[str, float]] = defaultdict(
            lambda: {"adopted": 0.0, "positive": 0.0, "negative": 0.0}
        )
        for row in conn.execute(
            """
            WITH current_reviews AS (
                SELECT candidate_id,
                       CASE state WHEN 'positive' THEN 1 WHEN 'negative' THEN -1 ELSE 0 END AS direction
                FROM candidate_reviews
                WHERE source = 'user'
                UNION ALL
                SELECT candidate_id, direction
                FROM (
                    SELECT candidate_id, direction,
                           ROW_NUMBER() OVER (
                               PARTITION BY candidate_id ORDER BY created_at DESC, id DESC
                           ) AS rn
                    FROM feedback_events
                    WHERE source = 'user'
                      AND candidate_id NOT IN (
                          SELECT candidate_id FROM candidate_reviews WHERE source = 'user'
                      )
                )
                WHERE rn = 1
            ), entity_candidates AS (
                SELECT cpc.entity_id, cpc.candidate_id, MAX(
                    CASE cpc.credit_type
                        WHEN 'primary' THEN 1.0 WHEN 'collaborator' THEN 0.75
                        WHEN 'remix' THEN 0.9 WHEN 'edit' THEN 0.7
                        WHEN 'vip' THEN 0.7 WHEN 'dub' THEN 0.65
                        WHEN 'rework' THEN 0.65 WHEN 'flip' THEN 0.55
                        WHEN 'refix' THEN 0.55 WHEN 'bootleg' THEN 0.45
                        WHEN 'featured' THEN 0.4 ELSE 0.0 END
                ) AS effect
                FROM candidate_producer_credits cpc
                GROUP BY cpc.entity_id, cpc.candidate_id
            )
            SELECT ec.entity_id, ec.effect,
                   CASE WHEN m.candidate_id IS NULL THEN 0 ELSE 1 END AS adopted,
                   COALESCE(lf.direction, 0) AS direction
            FROM entity_candidates ec
            LEFT JOIN candidate_collection_matches m ON m.candidate_id = ec.candidate_id
            LEFT JOIN current_reviews lf ON lf.candidate_id = ec.candidate_id
            """
        ):
            outcome = producer_outcomes[int(row["entity_id"])]
            effect = float(row["effect"])
            outcome["adopted"] += int(row["adopted"]) * effect
            outcome["positive"] += (int(row["direction"]) > 0) * effect
            outcome["negative"] += (int(row["direction"]) < 0) * effect

        producer_ids = {
            int(row["entity_id"])
            for row in conn.execute("SELECT entity_id FROM entity_roles WHERE role = 'producer'")
        }
        for entity_id in sorted(producer_ids):
            credited = producer_tracks[entity_id]
            active = [
                (key, effect, role, recent)
                for key, (effect, role, recent) in credited.items()
                if effect > 0
            ]
            recent_depth = sum(effect for _, effect, _, recent in active if recent)
            lifetime_depth = sum(effect for _, effect, _, _ in active)
            plays = sum(
                min(int(track_data[key]["play_count"]), 10) * effect
                for key, effect, _, _ in active
                if key in track_data
            )
            ratings = sum(
                min(max(int(track_data[key]["rating"]), 0), 5) * effect
                for key, effect, _, _ in active
                if key in track_data
            )
            outcomes = producer_outcomes[entity_id]
            components = {
                "recent_depth": round(min(recent_depth / max(caps["track_count"], 1), 1) * 30, 2),
                "lifetime_depth": round(
                    min(lifetime_depth / max(caps["track_count"], 1), 1) * 15, 2
                ),
                "capped_plays": round(min(plays / max(caps["play_count"], 1), 1) * 15, 2),
                "ratings": round(min(ratings / max(caps["rated_tracks"] * 5, 1), 1) * 10, 2),
                "adoption": round(min(outcomes["adopted"] / 3, 1) * 15, 2),
                "review": round(
                    min(outcomes["positive"] / 3, 1) * 10 - min(outcomes["negative"] / 3, 1) * 10,
                    2,
                ),
            }
            preference = preferences.get((entity_id, "producer"), "default")
            preference_points = PREFERENCE_POINTS[preference]
            evidence_score = max(0.0, min(100.0, sum(components.values())))
            score = max(0.0, min(100.0, evidence_score + preference_points))
            roles: dict[str, int] = defaultdict(int)
            for _, _, role, _ in active:
                roles[role] += 1
            evidence = {
                "dimensions": components,
                "preference": preference,
                "preference_points": preference_points,
                "evidence_score": evidence_score,
                "recent_tracks": sum(recent for _, _, _, recent in active),
                "lifetime_tracks": len(active),
                "capped_play_units": round(plays, 2),
                "rating_units": round(ratings, 2),
                "adopted_tracks": round(outcomes["adopted"], 2),
                "positive_latest_reviews": round(outcomes["positive"], 2),
                "negative_latest_reviews": round(outcomes["negative"], 2),
                "credit_roles": dict(sorted(roles.items())),
            }
            state = (
                "trusted"
                if evidence_score >= 70
                else "proven"
                if evidence_score >= 40
                else "promising"
                if evidence_score > 0
                else "uncalibrated"
            )
            self._save_projection(
                conn,
                entity_id,
                "producer",
                state,
                score,
                bool(recent_depth),
                bool(active) or preference in {"more", "favorite"},
                evidence,
                projected_at,
            )

        self._rebuild_selector_projections(conn, preferences, projected_at)

    def _rebuild_selector_projections(
        self,
        conn: sqlite3.Connection,
        preferences: dict[tuple[int, str], str],
        projected_at: str,
    ) -> None:
        outcomes: dict[int, dict[int, dict[str, Any]]] = defaultdict(dict)
        for row in conn.execute(
            """
            WITH current_reviews AS (
                SELECT candidate_id,
                       CASE state WHEN 'positive' THEN 1 WHEN 'negative' THEN -1 ELSE 0 END AS direction,
                       updated_at AS created_at
                FROM candidate_reviews
                WHERE source = 'user'
                UNION ALL
                SELECT candidate_id, direction, created_at
                FROM (
                    SELECT candidate_id, direction, created_at,
                           ROW_NUMBER() OVER (
                               PARTITION BY candidate_id ORDER BY created_at DESC, id DESC
                           ) AS rn
                    FROM feedback_events
                    WHERE source = 'user'
                      AND candidate_id NOT IN (
                          SELECT candidate_id FROM candidate_reviews WHERE source = 'user'
                      )
                )
                WHERE rn = 1
            ), attribution AS (
                SELECT DISTINCT ss.entity_id, ce.candidate_id
                FROM source_selectors ss
                JOIN candidate_evidence ce ON ce.source_set_id = ss.source_set_id
            )
            SELECT a.entity_id, a.candidate_id, COALESCE(lf.direction, 0) AS direction,
                   lf.created_at AS reviewed_at, m.adopted_at,
                   CASE WHEN m.candidate_id IS NULL THEN 0 ELSE 1 END AS adopted,
                   COALESCE(r.play_count, 0) AS play_count, COALESCE(r.rating, 0) AS rating
            FROM attribution a
            LEFT JOIN current_reviews lf ON lf.candidate_id = a.candidate_id
            LEFT JOIN candidate_collection_matches m ON m.candidate_id = a.candidate_id
            LEFT JOIN rekordbox_tracks r ON r.canonical_key = m.canonical_key
            ORDER BY a.entity_id, a.candidate_id
            """
        ):
            outcomes[int(row["entity_id"])][int(row["candidate_id"])] = dict(row)

        direct_diagnostics = {
            int(row["entity_id"]): {
                "tracks": int(row["tracks"]),
                "capped_plays": int(row["plays"]),
                "rated_tracks": int(row["rated"]),
            }
            for row in conn.execute(
                """
                SELECT cpc.entity_id, COUNT(DISTINCT cpc.collection_track_key) AS tracks,
                       SUM(MIN(r.play_count, 10)) AS plays,
                       COUNT(DISTINCT CASE WHEN r.rating > 0 THEN cpc.collection_track_key END) AS rated
                FROM collection_producer_credits cpc
                JOIN rekordbox_tracks r ON r.canonical_key = cpc.collection_track_key
                GROUP BY cpc.entity_id
                """
            )
        }
        selector_ids = {
            int(row["entity_id"])
            for row in conn.execute("SELECT entity_id FROM entity_roles WHERE role = 'selector'")
        }
        now = datetime.fromisoformat(projected_at.replace("Z", "+00:00"))
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        for entity_id in sorted(selector_ids):
            rows = list(outcomes[entity_id].values())
            adopted = [row for row in rows if row["adopted"]]
            positive = [row for row in rows if int(row["direction"]) > 0]
            negative = [row for row in rows if int(row["direction"]) < 0]
            successful = [row for row in rows if row["adopted"] or int(row["direction"]) > 0]
            success_dates = {
                str(row["adopted_at"] or row["reviewed_at"])[:10]
                for row in successful
                if row["adopted_at"] or row["reviewed_at"]
            }
            engagement = sum(
                min(int(row["play_count"]), 10) + min(max(int(row["rating"]), 0), 5) * 5
                for row in adopted
            )
            outcome_dates = [
                str(value)
                for row in successful
                for value in (row["adopted_at"], row["reviewed_at"])
                if value
            ]
            latest_outcome = max(outcome_dates, default=None)
            recency_points = 0.0
            if latest_outcome:
                latest = datetime.fromisoformat(latest_outcome.replace("Z", "+00:00"))
                if latest.tzinfo is None:
                    latest = latest.replace(tzinfo=UTC)
                days = max((now - latest).days, 0)
                recency_points = round(max(0.0, 10.0 * (1 - days / 365)), 2)
            preference = preferences.get((entity_id, "selector"), "default")
            preference_points = PREFERENCE_POINTS[preference]
            evidence_score = max(
                0.0,
                min(
                    100.0,
                    min(len(adopted), 3) * 12
                    + min(len(positive), 3) * 8
                    - min(len(negative), 3) * 12
                    + min(engagement, 30)
                    + min(len(success_dates), 3) * 5
                    + recency_points,
                ),
            )
            score = max(0.0, min(100.0, evidence_score + preference_points))
            successful_tracks = len(successful)
            if (
                successful_tracks >= 3
                and len(success_dates) >= 3
                and len(positive) >= len(negative)
            ):
                state = "trusted"
            elif successful_tracks >= 2 and len(success_dates) >= 2:
                state = "proven"
            elif successful_tracks >= 1:
                state = "promising"
            else:
                state = "uncalibrated"
            direct = direct_diagnostics.get(
                entity_id, {"tracks": 0, "capped_plays": 0, "rated_tracks": 0}
            )
            evidence = {
                "attributable_outcomes": len(rows),
                "adopted_tracks": len(adopted),
                "positive_latest_reviews": len(positive),
                "negative_latest_reviews": len(negative),
                "capped_engagement": min(engagement, 30),
                "distinct_successful_tracks": successful_tracks,
                "distinct_success_dates": len(success_dates),
                "latest_success_at": latest_outcome,
                "recency_points": recency_points,
                "preference": preference,
                "preference_points": preference_points,
                "evidence_score": evidence_score,
                "direct_collection_name_match": {
                    **direct,
                    "diagnostic_only": True,
                    "qualifies_trust": False,
                },
            }
            self._save_projection(
                conn,
                entity_id,
                "selector",
                state,
                score,
                True,
                state != "uncalibrated" or preference in {"more", "favorite"},
                evidence,
                projected_at,
            )

    @staticmethod
    def _save_projection(
        conn: sqlite3.Connection,
        entity_id: int,
        role: str,
        state: str,
        score: float,
        in_recent_window: bool,
        anchor_eligible: bool,
        evidence: dict[str, Any],
        projected_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO entity_role_evidence (
                entity_id, role, projection_version, state, score, in_recent_window,
                anchor_eligible, evidence_json, projected_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entity_id,
                role,
                PROJECTION_VERSION,
                state,
                round(score, 2),
                int(in_recent_window),
                int(anchor_eligible),
                json.dumps(evidence, sort_keys=True),
                projected_at,
            ),
        )

    def backfill(self, conn: sqlite3.Connection) -> None:
        for row in conn.execute(
            """
            SELECT d.id, d.candidate_id, d.source, d.source_url, d.context_json,
                   d.discovered_at, c.artist, c.title
            FROM discoveries d
            JOIN candidate_tracks c ON c.id = d.candidate_id
            ORDER BY d.id
            """
        ).fetchall():
            try:
                context = json.loads(row["context_json"])
            except (TypeError, json.JSONDecodeError):
                context = {"legacy_context": row["context_json"]}
            if not isinstance(context, dict):
                context = {"legacy_context": context}
            source_set_id = self._source_set(
                conn,
                source=row["source"],
                source_url=row["source_url"],
                context=context,
                parser_method=BACKFILL_METHOD,
                parser_version=BACKFILL_VERSION,
                confidence=0.75,
                verification_status="unverified",
                observed_at=row["discovered_at"],
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO candidate_evidence (
                    discovery_id, candidate_id, source_set_id, raw_artist, raw_title,
                    raw_context_json, parser_method, parser_version, confidence,
                    verification_status, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0.75, 'unverified', ?)
                """,
                (
                    row["id"],
                    row["candidate_id"],
                    source_set_id,
                    row["artist"],
                    row["title"],
                    row["context_json"],
                    BACKFILL_METHOD,
                    BACKFILL_VERSION,
                    row["discovered_at"],
                ),
            )

        for row in conn.execute(
            """
            SELECT ca.candidate_id, ca.entity_id, ca.role, e.name,
                   COALESCE(c.created_at, datetime('now')) AS observed_at
            FROM candidate_artists ca
            JOIN candidate_tracks c ON c.id = ca.candidate_id
            JOIN entities e ON e.id = ca.entity_id
            """
        ).fetchall():
            self.record_candidate_credit(
                conn,
                candidate_id=row["candidate_id"],
                entity_id=row["entity_id"],
                credit_type=row["role"],
                raw_name=row["name"],
                observed_at=row["observed_at"],
                parser_method=BACKFILL_METHOD,
                parser_version=BACKFILL_VERSION,
                confidence=0.75,
                verification_status="unverified",
            )
            self.db.entities._observe_role(
                conn, row["entity_id"], "producer", "observed", row["observed_at"]
            )

        for row in conn.execute(
            """
            SELECT DISTINCT ss.id AS source_set_id, ds.entity_id, e.name,
                   MIN(d.discovered_at) AS first_seen
            FROM discovery_selectors ds
            JOIN discoveries d ON d.id = ds.discovery_id
            JOIN candidate_evidence ce ON ce.discovery_id = d.id
            JOIN source_sets ss ON ss.id = ce.source_set_id
            JOIN entities e ON e.id = ds.entity_id
            GROUP BY ss.id, ds.entity_id, e.name
            """
        ).fetchall():
            self.record_source_selector(
                conn,
                source_set_id=row["source_set_id"],
                entity_id=row["entity_id"],
                raw_name=row["name"],
                observed_at=row["first_seen"],
                parser_method=BACKFILL_METHOD,
                parser_version=BACKFILL_VERSION,
                confidence=0.75,
                verification_status="unverified",
            )
            self.db.entities._observe_role(
                conn, row["entity_id"], "selector", "observed", row["first_seen"]
            )

        collection_rows = conn.execute(
            "SELECT canonical_key, artist, title, imported_at FROM rekordbox_tracks"
        ).fetchall()
        for row in collection_rows:
            for raw_name, credit_type in self._track_credits(row["artist"], row["title"]):
                entity_id = self.db.entities._get_or_create_entity(conn, raw_name)
                if not entity_id:
                    continue
                conn.execute(
                    """
                    INSERT OR IGNORE INTO collection_producer_credits (
                        collection_track_key, entity_id, credit_type, raw_name, parser_method,
                        parser_version, confidence, verification_status, in_recent_window,
                        first_seen_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 0.75, 'unverified', 0, ?, ?)
                    """,
                    (
                        row["canonical_key"],
                        entity_id,
                        credit_type,
                        raw_name,
                        BACKFILL_METHOD,
                        BACKFILL_VERSION,
                        row["imported_at"],
                        row["imported_at"],
                    ),
                )
                self.db.entities._observe_role(
                    conn, entity_id, "producer", "observed", row["imported_at"]
                )

    def health(self, low_confidence_threshold: float = 0.8) -> dict[str, object]:
        with self.db.connect_read_only() as conn:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "candidate_evidence" not in tables:
                return {"available": False, "low_confidence": 0, "suspicious": 0, "orphaned": 0}
            low_confidence = sum(
                conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE confidence < ?",
                    (low_confidence_threshold,),
                ).fetchone()[0]
                for table in (
                    "source_sets",
                    "candidate_evidence",
                    "candidate_producer_credits",
                    "collection_producer_credits",
                    "source_selectors",
                )
            )
            suspicious = conn.execute(
                """
                SELECT COUNT(*) FROM source_sets
                WHERE canonical_url = '' OR raw_url = '' OR parser_method = '' OR parser_version = ''
                """
            ).fetchone()[0]
            suspicious += conn.execute(
                """
                SELECT COUNT(*) FROM candidate_producer_credits
                WHERE raw_name = '' OR credit_type NOT IN (
                    'primary', 'collaborator', 'featured', 'remix', 'edit', 'bootleg',
                    'vip', 'dub', 'rework', 'flip', 'refix', 'incidental', 'unknown'
                )
                """
            ).fetchone()[0]
            suspicious += conn.execute(
                """
                SELECT COUNT(*) FROM candidate_evidence
                WHERE raw_artist = '' OR raw_title = '' OR parser_method = '' OR parser_version = ''
                """
            ).fetchone()[0]
            suspicious += conn.execute(
                """
                SELECT COUNT(*) FROM collection_producer_credits
                WHERE raw_name = '' OR credit_type = '' OR parser_method = '' OR parser_version = ''
                """
            ).fetchone()[0]
            suspicious += conn.execute(
                """
                SELECT COUNT(*) FROM source_selectors
                WHERE raw_name = '' OR parser_method = '' OR parser_version = ''
                """
            ).fetchone()[0]
            orphaned = conn.execute(
                """
                SELECT COUNT(*) FROM candidate_evidence ce
                LEFT JOIN discoveries d ON d.id = ce.discovery_id
                LEFT JOIN candidate_tracks c ON c.id = ce.candidate_id
                LEFT JOIN source_sets ss ON ss.id = ce.source_set_id
                WHERE d.id IS NULL OR c.id IS NULL OR ss.id IS NULL
                """
            ).fetchone()[0]
            orphaned += conn.execute(
                """
                SELECT COUNT(*) FROM source_sets ss
                LEFT JOIN source_families sf ON sf.id = ss.source_family_id
                WHERE sf.id IS NULL
                """
            ).fetchone()[0]
            return {
                "available": True,
                "low_confidence": int(low_confidence),
                "suspicious": int(suspicious),
                "orphaned": int(orphaned),
            }

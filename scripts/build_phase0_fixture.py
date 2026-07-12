from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from crate_digger.db import Database

FIXED_TIME = "2026-07-01T12:00:00+00:00"


def build_fixture(output: Path) -> None:
    """Create a deterministic synthetic database without reading local collection data."""
    output.unlink(missing_ok=True)
    db = Database(output)
    db.init()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO rekordbox_imports (id, imported_at, track_count) VALUES (1, ?, 5)",
            (FIXED_TIME,),
        )
        conn.executemany(
            """
            INSERT INTO rekordbox_tracks (
                id, track_id, artist, title, genre, date_added, play_count, rating,
                canonical_artist, canonical_title, canonical_key, imported_at
            ) VALUES (?, ?, ?, ?, 'Fixture House', ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    "fixture-rb-1",
                    "Fixture Legacy Producer",
                    "Older Keeper",
                    "2020-01-01",
                    14,
                    5,
                    "fixture legacy producer",
                    "older keeper",
                    "fixture legacy producer:older keeper",
                    FIXED_TIME,
                ),
                (
                    2,
                    "fixture-rb-2",
                    "Fixture Shared Name",
                    "Name Collision",
                    "2021-01-01",
                    3,
                    0,
                    "fixture shared name",
                    "name collision",
                    "fixture shared name:name collision",
                    FIXED_TIME,
                ),
                (
                    3,
                    "fixture-rb-3",
                    "Fixture Primary",
                    "Current Signal",
                    "2026-06-15",
                    8,
                    4,
                    "fixture primary",
                    "current signal",
                    "fixture primary:current signal",
                    FIXED_TIME,
                ),
                (
                    4,
                    "fixture-rb-4",
                    "Fixture Primary",
                    "Supported Tool",
                    "2026-06-20",
                    1,
                    0,
                    "fixture primary",
                    "supported tool",
                    "fixture primary:supported tool",
                    FIXED_TIME,
                ),
                (
                    5,
                    "fixture-rb-5",
                    "Fixture Collaborator",
                    "Current Tool (Fixture Remixer Remix)",
                    "2026-06-25",
                    9,
                    4,
                    "fixture collaborator",
                    "current tool fixture remixer remix",
                    "fixture collaborator:current tool fixture remixer remix",
                    FIXED_TIME,
                ),
            ],
        )
        conn.executemany(
            """
            INSERT INTO artist_scores (
                canonical_artist, display_artist, track_count, newest_added, newest_year,
                total_plays, rated_tracks, lifetime_track_count, lifetime_total_plays,
                lifetime_rated_tracks, priority_score, in_recent_window, updated_at
            ) VALUES (?, ?, 1, ?, 2026, ?, ?, 1, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "fixture legacy producer",
                    "Fixture Legacy Producer",
                    "2020-01-01",
                    14,
                    1,
                    14,
                    1,
                    25,
                    0,
                    FIXED_TIME,
                ),
                (
                    "fixture shared name",
                    "Fixture Shared Name",
                    "2021-01-01",
                    3,
                    0,
                    3,
                    0,
                    12,
                    0,
                    FIXED_TIME,
                ),
                ("fixture primary", "Fixture Primary", "2026-06-15", 8, 1, 8, 1, 60, 1, FIXED_TIME),
            ],
        )
        conn.execute(
            """
            INSERT INTO library_tracks (
                artist, title, path, canonical_artist, canonical_title, canonical_key, scanned_at
            ) VALUES ('Fixture Owned', 'Fixture Owned Track', '/fixture/music/owned.flac',
                      'fixture owned', 'fixture owned track', 'fixture owned:fixture owned track', ?)
            """,
            (FIXED_TIME,),
        )
        entities = (
            "Fixture Primary",
            "Fixture Collaborator",
            "Fixture Remixer",
            "Fixture Editor",
            "Fixture Malformed Credit",
            "Fixture Shared Name",
            "Fixture Uncalibrated Selector",
            "Fixture Adopted Selector",
            "Fixture Engaged Selector",
            "Fixture Favorite Selector",
            "Fixture Less Selector",
            "Fixture Blocked Selector",
        )
        conn.executemany(
            "INSERT INTO entities (id, name, canonical_name) VALUES (?, ?, ?)",
            [(index, name, name.lower()) for index, name in enumerate(entities, start=1)],
        )
        producer_ids = (1, 2, 3, 4, 5, 6)
        selector_ids = (6, 7, 8, 9, 10, 11, 12)
        conn.executemany(
            "INSERT INTO entity_roles (entity_id, role, source, created_at, updated_at) VALUES (?, 'producer', 'observed', ?, ?)",
            [(entity_id, FIXED_TIME, FIXED_TIME) for entity_id in producer_ids],
        )
        conn.executemany(
            "INSERT INTO entity_roles (entity_id, role, source, created_at, updated_at) VALUES (?, 'selector', ?, ?, ?)",
            [
                (
                    entity_id,
                    "manual" if entity_id in (10, 11, 12) else "observed",
                    FIXED_TIME,
                    FIXED_TIME,
                )
                for entity_id in selector_ids
            ],
        )
        candidates = [
            (
                1,
                "Fixture Primary",
                "Supported Tool",
                "fixture primary",
                "supported tool",
                "fixture primary:supported tool",
            ),
            (
                2,
                "Fixture Collaborator",
                "Current Tool (Fixture Remixer Remix)",
                "fixture collaborator",
                "current tool fixture remixer remix",
                "fixture collaborator:current tool fixture remixer remix",
            ),
            (
                3,
                "Fixture Primary",
                "Saturated Tool (Fixture Editor Edit)",
                "fixture primary",
                "saturated tool fixture editor edit",
                "fixture primary:saturated tool fixture editor edit",
            ),
            (
                4,
                "Fixture Primary",
                "Broken (Fixture Malformed Credit Remix",
                "fixture primary",
                "broken fixture malformed credit remix",
                "fixture primary:broken fixture malformed credit remix",
            ),
        ]
        conn.executemany(
            """
            INSERT INTO candidate_tracks (
                id, artist, title, canonical_artist, canonical_title, canonical_key, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*candidate, FIXED_TIME, FIXED_TIME) for candidate in candidates],
        )
        conn.executemany(
            "INSERT INTO candidate_artists VALUES (?, ?, ?)",
            [
                (1, 1, "primary"),
                (1, 2, "collaborator"),
                (2, 3, "remix"),
                (3, 4, "edit"),
                (4, 5, "unknown"),
            ],
        )
        discoveries = [
            (1, 1, 7, "repeat-a"),
            (2, 1, 7, "repeat-b"),
            (3, 1, 8, "independent"),
            (4, 2, 6, "shared-name"),
            (5, 2, 9, "engaged"),
            (6, 3, 8, "broad-a"),
            (7, 3, 9, "broad-b"),
            (8, 3, 10, "broad-c"),
            (9, 3, 11, "broad-d"),
            (10, 4, 12, "blocked"),
        ]
        for discovery_id, candidate_id, selector_id, slug in discoveries:
            context = json.dumps({"tracklist_title": f"{entities[selector_id - 1]} @ Fixture Club"})
            conn.execute(
                """
                INSERT INTO discoveries (
                    id, candidate_id, source, source_url, context_json, context_hash, discovered_at
                ) VALUES (?, ?, 'fixture', ?, ?, ?, '2026-06-01T12:00:00+00:00')
                """,
                (
                    discovery_id,
                    candidate_id,
                    f"https://example.invalid/{slug}",
                    context,
                    f"hash-{discovery_id}",
                ),
            )
            conn.execute(
                "INSERT INTO discovery_selectors VALUES (?, ?)", (discovery_id, selector_id)
            )
        conn.executemany(
            "INSERT INTO entity_role_overrides VALUES (?, 'selector', ?, ?)",
            [(10, "favorite", FIXED_TIME), (11, "less", FIXED_TIME), (12, "block", FIXED_TIME)],
        )
        conn.executemany(
            "INSERT INTO manual_scores VALUES (?, ?, 1, ?, ?, ?, ?)",
            [
                (
                    "Fixture Favorite Selector",
                    "fixture favorite selector",
                    150,
                    10,
                    FIXED_TIME,
                    FIXED_TIME,
                ),
                ("Fixture Less Selector", "fixture less selector", -50, -3, FIXED_TIME, FIXED_TIME),
                (
                    "Fixture Blocked Selector",
                    "fixture blocked selector",
                    -999,
                    -10,
                    FIXED_TIME,
                    FIXED_TIME,
                ),
            ],
        )
        conn.executemany(
            """
            INSERT INTO candidate_collection_matches (
                candidate_id, rekordbox_track_id, canonical_key, match_method,
                confidence, adopted_at, import_id
            ) VALUES (?, ?, ?, 'exact', 1.0, ?, 1)
            """,
            [
                (1, "fixture-rb-4", "fixture primary:supported tool", "2026-06-20T12:00:00+00:00"),
                (
                    2,
                    "fixture-rb-5",
                    "fixture collaborator:current tool fixture remixer remix",
                    "2026-06-25T12:00:00+00:00",
                ),
            ],
        )
        conn.executemany(
            """
            INSERT INTO evaluations (
                candidate_id, approved, score, reason, tags_json, risk_flags_json,
                scorecard_json, prompt_version, model_id, evaluated_at
            ) VALUES (?, ?, ?, ?, '[]', '[]', '{}', 'fixture-v1', 'fixture-model', ?)
            """,
            [
                (1, 1, 82, "Synthetic supported example", FIXED_TIME),
                (3, 0, 35, "Synthetic saturated example", FIXED_TIME),
            ],
        )
        conn.execute(
            "INSERT INTO feedback_events (candidate_id, direction, source, created_at) VALUES (1, 1, 'user', ?)",
            (FIXED_TIME,),
        )
        conn.execute(
            "INSERT INTO runs VALUES (1, 'dig', ?, ?, 'completed', '')", (FIXED_TIME, FIXED_TIME)
        )
        conn.executemany("INSERT INTO run_candidates VALUES (1, ?)", [(1,), (2,), (3,), (4,)])
        conn.execute(
            """
            INSERT INTO tidal_matches VALUES (
                1, 'fixture-tidal-1', 'Fixture Primary', 'Supported Tool',
                'https://example.invalid/tidal/1', NULL, 99, ?
            )
            """,
            (FIXED_TIME,),
        )
        conn.execute(
            "INSERT INTO report_snapshots VALUES (1, 'fixture', 'Fixture', 'json', '{}', '{}', ?)",
            (FIXED_TIME,),
        )
    with sqlite3.connect(output, isolation_level=None) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode=DELETE")
    for suffix in ("-shm", "-wal"):
        output.with_name(output.name + suffix).unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build_fixture(args.output)


if __name__ == "__main__":
    main()

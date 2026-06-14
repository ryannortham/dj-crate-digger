from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from crate_digger.db import Database


@pytest.fixture
def db(tmp_path: Path):
    db_path = tmp_path / "test.db"
    db = Database(db_path)
    db.init()
    return db


def test_stale_entities_logic(db: Database):
    # Add an entity that was updated long ago
    old_time = (datetime.now(UTC) - timedelta(days=10)).isoformat()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO entities (name, canonical_name, last_updated_at) VALUES (?, ?, ?)",
            ("Old Entity", "old-entity", old_time),
        )

    # Add an entity that was updated recently
    recent_time = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO entities (name, canonical_name, last_updated_at, tidal_url) VALUES (?, ?, ?, ?)",  # noqa: E501
            ("Recent Entity", "recent-entity", recent_time, "some-url"),
        )

    # Add an entity with NULL last_updated_at
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO entities (name, canonical_name, last_updated_at) VALUES (?, ?, ?)",
            ("New Entity", "new-entity", None),
        )

    # Add an entity with missing tidal_url
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO entities (name, canonical_name, tidal_url, last_updated_at) VALUES (?, ?, ?, ?)",  # noqa: E501
            ("Failed Entity", "failed-entity", None, recent_time),
        )

    stale = db.entities.stale_entities()
    names = [e["name"] for e in stale]

    assert "Old Entity" in names
    assert "New Entity" in names
    assert "Failed Entity" in names
    assert "Recent Entity" not in names

from pathlib import Path

from fastapi.routing import APIRoute

from crate_digger import api
from crate_digger.db import Database


def test_legacy_authorities_have_no_runtime_consumers() -> None:
    routes = {route.path for route in api.app.routes if isinstance(route, APIRoute)}

    assert "/api/v1/rankings" not in routes
    assert not any(path.startswith("/api/v1/rankings/") for path in routes)

    root = Path(__file__).parents[1] / "crate_digger"
    runtime = "\n".join(
        path.read_text(encoding="utf-8")
        for path in root.rglob("*.py")
        if path.name not in {"__init__.py", "schema.py", "diagnostics.py"}
    )
    assert "selector_scores" not in runtime
    assert "manual_scores" not in runtime


def test_legacy_manual_scores_migrate_once_to_role_preferences(tmp_path: Path) -> None:
    db = Database(tmp_path / "legacy.sqlite")
    db.init()
    with db.connect() as conn:
        conn.execute("DELETE FROM schema_migrations")
        conn.executemany(
            """
            INSERT INTO manual_scores (
                name, canonical_name, is_selector, search_modifier,
                curation_modifier, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, '2026-01-01', '2026-01-01')
            """,
            [
                ("Legacy Producer", "legacy producer", 0, 150, 10),
                ("Legacy Selector", "legacy selector", 1, -50, -3),
                ("Legacy Block", "legacy block", 1, -999, -10),
            ],
        )

    db.init()
    with db.connect() as conn:
        preferences = conn.execute(
            """
            SELECT e.canonical_name, ero.role, ero.preference
            FROM entity_role_overrides ero
            JOIN entities e ON e.id = ero.entity_id
            ORDER BY e.canonical_name
            """
        ).fetchall()
        producer_id = conn.execute(
            "SELECT id FROM entities WHERE canonical_name = 'legacy producer'"
        ).fetchone()[0]
    assert [tuple(row) for row in preferences] == [
        ("legacy block", "selector", "block"),
        ("legacy producer", "producer", "favorite"),
        ("legacy selector", "selector", "less"),
    ]

    db.entities.clear_preference(producer_id, "producer")
    db.init()
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT 1 FROM entity_role_overrides WHERE entity_id = ? AND role = 'producer'",
                (producer_id,),
            ).fetchone()
            is None
        )
        assert conn.execute("SELECT COUNT(*) FROM manual_scores").fetchone()[0] == 3

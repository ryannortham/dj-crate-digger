"""Latest usable fits with exact-input provenance; failed refreshes never replace them."""

import json


def load(conn, taste_model, model, track_ids=None):
    if track_ids == []:
        return []
    where = (
        " AND a.track_id IN (" + ",".join("?" for _ in track_ids) + ")"
        if track_ids is not None
        else ""
    )
    rows = [
        dict(row)
        for row in conn.execute(
            "SELECT a.*, j.value FROM track_assessments a JOIN judgements j ON j.input_hash=a.input_hash "  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
            "WHERE a.taste_model=? AND a.model=? AND j.value IS NOT NULL" + where,
            (taste_model, model, *(track_ids or [])),
        )
    ]
    # Share each batch's context text across its receipts instead of copying it per track.
    contexts = {
        key: conn.execute("SELECT baseline FROM assessment_contexts WHERE id=?", (key,)).fetchone()[
            0
        ]
        for key in {row["context_id"] for row in rows}
    }
    return [row | {"baseline": contexts[row["context_id"]]} for row in rows]


def save(conn, track_id, taste_model, model, input_hash, context_id, baseline):
    conn.execute(
        "INSERT OR IGNORE INTO assessment_contexts VALUES (?, ?, ?)",
        (context_id, taste_model, json.dumps(baseline)),
    )
    conn.execute(
        "INSERT INTO track_assessments VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(track_id,taste_model,model) DO UPDATE SET "
        "input_hash=excluded.input_hash,context_id=excluded.context_id,assessed_at=excluded.assessed_at",
        (
            track_id,
            taste_model,
            model,
            input_hash,
            context_id,
            conn.execute(
                "SELECT created_at FROM judgements WHERE input_hash=?", (input_hash,)
            ).fetchone()[0],
        ),
    )


def prune_contexts(conn):
    conn.execute(
        "DELETE FROM assessment_contexts WHERE id NOT IN (SELECT context_id FROM track_assessments)"
    )

"""Explicit whole-name rules and aliases; raw names and historical snapshots survive."""

from __future__ import annotations

from collections import defaultdict

from crate_digger.db.settings import SettingsRepository
from crate_digger.db.tracks import parse_credits
from crate_digger.text.normalise import clean_token
from crate_digger.text.set_titles import djs_from_title
from crate_digger.text.validation import display_name

KEY = "artist_name_rules"


def rules(conn) -> list[dict]:
    return SettingsRepository().get(conn, KEY) or []


def aliases(conn) -> dict[str, str]:
    return {clean_token(v): r["name"] for r in rules(conn) for v in r["variants"]}


def resolve(conn, name: str) -> str:
    return aliases(conn).get(clean_token(name), name)


def person_id(conn, value: int) -> int:
    row = conn.execute("SELECT name FROM people WHERE id=?", (value,)).fetchone()
    if row is None:
        return value
    target = conn.execute(
        "SELECT id FROM people WHERE canonical_name=?", (clean_token(resolve(conn, row[0])),)
    ).fetchone()
    return target[0] if target else value


def protected_names(conn) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n for r in rules(conn) for n in [r["name"], *r["variants"]]))


def validate(conn, name: str, variants: list[str]) -> dict:
    name = display_name(name, limit=200, label="Artist name")
    if not isinstance(variants, list) or len(variants) > 50:
        raise ValueError("Use at most 50 variants, each between 1 and 200 characters")
    variants = [display_name(v, limit=200, label="Artist variant") for v in variants]
    if not clean_token(name) or any(not clean_token(v) for v in variants):
        raise ValueError("Enter an artist name with visible characters")
    key = clean_token(name)
    mapping = aliases(conn)
    if key in mapping:
        raise ValueError(f"{name} is already merged into {mapping[key]}")
    existing = rules(conn)
    previous = next((r for r in existing if clean_token(r["name"]) == key), None)
    combined = {
        clean_token(v): v.strip()
        for v in [*(previous or {}).get("variants", []), *variants]
        if clean_token(v) != key
    }
    for group in existing:
        if clean_token(group["name"]) in combined:
            combined.update({clean_token(v): v for v in group["variants"]})
    for variant in combined:
        if variant in mapping and clean_token(mapping[variant]) not in {key, *combined}:
            raise ValueError(f"{combined[variant]} is already merged into {mapping[variant]}")
    if len(combined) > 50:
        raise ValueError("Use at most 50 variants in one merged artist")
    return {"name": previous["name"] if previous else name, "variants": list(combined.values())}


def _merge(conn, db, rule, conflicts):
    target = db.people.get_or_create(conn, rule["name"])
    conn.execute("UPDATE people SET name=? WHERE id=?", (rule["name"], target))
    for variant in rule["variants"]:
        row = conn.execute(
            "SELECT id FROM people WHERE canonical_name=?", (clean_token(variant),)
        ).fetchone()
        if row is None or row[0] == target:
            continue
        old = row[0]
        for table, values in (
            ("person_prefs", ("preference", "scope")),
            ("artist_adjustments", ("value",)),
        ):
            for source in conn.execute(f"SELECT * FROM {table} WHERE person_id=?", (old,)):  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
                other = conn.execute(
                    f"SELECT * FROM {table} WHERE person_id=? AND role=?",  # noqa: S608 - Internal table name; values are bound separately.
                    (target, source["role"]),
                ).fetchone()
                if other and any(source[v] != other[v] for v in values):
                    conflicts.append(
                        f"{variant} and {rule['name']} have different {source['role']} settings. Make them agree before merging."
                    )
        if conn.execute(
            "SELECT 1 FROM dig_selectors WHERE person_id=? AND removed=0", (old,)
        ).fetchone():
            conflicts.append(f"Remove {variant} from the pending dig before merging.")
        # IDs and raw observations are retained. Move relational evidence, collapsing only
        # duplicate relation keys. Provider metadata keeps its original copy as provenance.
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for table in tables:
            if not any(
                r["from"] == "person_id" and r["table"] == "people"
                for r in conn.execute(f'PRAGMA foreign_key_list("{table}")')
            ):
                continue
            if table in ("person_artwork", "person_biographies"):
                columns = [r["name"] for r in conn.execute(f'PRAGMA table_info("{table}")')]
                selected = ["?" if c == "person_id" else f'"{c}"' for c in columns]
                conn.execute(
                    f'INSERT OR IGNORE INTO "{table}" SELECT {", ".join(selected)} FROM "{table}" WHERE person_id=?',  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
                    (target, old),
                )
            else:
                # Keep the newest source cooldown when both spellings have been searched.
                if table == "search_target_checks":
                    conn.execute(
                        "DELETE FROM search_target_checks WHERE person_id=? AND EXISTS (SELECT 1 FROM search_target_checks s WHERE s.person_id=? AND s.source=search_target_checks.source AND s.checked_at>search_target_checks.checked_at)",
                        (target, old),
                    )
                conn.execute(
                    f'UPDATE OR IGNORE "{table}" SET person_id=? WHERE person_id=?',  # noqa: S608 - Internal table name; values are bound separately.
                    (target, old),
                )
                conn.execute(f'DELETE FROM "{table}" WHERE person_id=?', (old,))  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.


def change(
    conn, db, name: str, variants: list[str], *, remove=False, variant: str | None = None
) -> dict:
    """Apply inside the caller's transaction (or an in-memory preview copy)."""
    if variant is not None:
        variant = display_name(variant, limit=200, label="Artist variant")
    rule = validate(conn, name, variants)
    previous = rules(conn)
    before_names = protected_names(conn)
    before_aliases = aliases(conn)
    replaced = {clean_token(n) for n in [rule["name"], *rule["variants"]]}
    updated = [r for r in previous if clean_token(r["name"]) not in replaced]
    if (
        remove
        and variant is not None
        and any(clean_token(r["name"]) == clean_token(rule["name"]) for r in previous)
    ):
        updated.append(
            rule
            | {"variants": [v for v in rule["variants"] if clean_token(v) != clean_token(variant)]}
        )
    elif not remove:
        updated.append(rule)
    SettingsRepository().put(conn, KEY, updated)
    after_names = protected_names(conn)
    after_aliases = aliases(conn)
    observations = defaultdict(list)
    for row in conn.execute("SELECT track_id, source, artist, title FROM track_observations"):
        observations[row["track_id"]].append(dict(row))
    changes = []
    for track in conn.execute("SELECT id, artist, title FROM tracks ORDER BY id").fetchall():
        tid = track["id"]
        inputs = observations[tid] or [dict(track) | {"source": "legacy"}]

        def credits(items, preserved, mapping):
            return {
                (mapping.get(clean_token(n), n), role)
                for obs in items
                for n, role in parse_credits(obs["artist"], obs["title"], preserved)
            }

        old = credits(inputs, before_names, before_aliases)
        new = credits(inputs, after_names, after_aliases)
        if old == new:
            continue
        changes.append(
            {
                "track_id": tid,
                "artist": track["artist"],
                "title": track["title"],
                "before": sorted(old),
                "after": sorted(new),
            }
        )
        conn.execute("DELETE FROM track_credits WHERE track_id=?", (tid,))
        for n, role in sorted(new):
            pid = db.people.get_or_create(conn, n)
            conn.execute("INSERT OR IGNORE INTO track_credits VALUES (?, ?, ?)", (tid, pid, role))
        for source in {obs["source"] for obs in inputs if obs["source"].startswith("collection:")}:
            collection = source.removeprefix("collection:")
            items = [obs for obs in inputs if obs["source"] == source]
            was = credits(items, before_names, before_aliases)
            becomes = credits(items, after_names, after_aliases)
            for n, role in was - becomes:
                conn.execute(
                    "DELETE FROM collection_credits WHERE collection=? AND track_id=? AND role=? AND person_id IN (SELECT id FROM people WHERE canonical_name=?)",
                    (collection, tid, role, clean_token(n)),
                )
            for n, role in becomes - was:
                pid = db.people.get_or_create(conn, n)
                conn.execute(
                    "INSERT OR IGNORE INTO collection_credits VALUES (?, ?, ?, ?)",
                    (collection, tid, pid, role),
                )
    curator_changes = _change_curators(
        conn, db, before_aliases, after_aliases, before_names, after_names
    )
    conflicts = []
    if not remove:
        _merge(conn, db, rule, conflicts)
    return {
        "name": rule["name"],
        "variants": rule["variants"],
        "removed": remove,
        "variant": variant,
        "credit_changes": changes,
        "curator_changes": curator_changes,
        "conflicts": conflicts,
        "applied": False,
    }


def _change_curators(conn, db, before_aliases, after_aliases, before_names, after_names):
    curator_changes = []
    for row in conn.execute("SELECT id, title FROM tracklists WHERE kind='set'").fetchall():
        old = {
            before_aliases.get(clean_token(n), n)
            for n in djs_from_title(row["title"], before_names)
        }
        new = {
            after_aliases.get(clean_token(n), n) for n in djs_from_title(row["title"], after_names)
        }
        if old == new:
            continue
        current = {
            r[0]
            for r in conn.execute(
                "SELECT p.name FROM tracklist_curators c JOIN people p ON p.id=c.person_id WHERE c.tracklist_id=?",
                (row["id"],),
            )
        }
        if not {clean_token(n) for n in old} <= {clean_token(n) for n in current}:
            continue
        for n in old - new:
            conn.execute(
                "DELETE FROM tracklist_curators WHERE tracklist_id=? AND person_id IN (SELECT id FROM people WHERE canonical_name=?)",
                (row["id"], clean_token(n)),
            )
        for n in new - old:
            pid = db.people.get_or_create(conn, n)
            conn.execute("INSERT OR IGNORE INTO tracklist_curators VALUES (?, ?)", (row["id"], pid))
        curator_changes.append(
            {
                "tracklist_id": row["id"],
                "title": row["title"],
                "before": sorted(old),
                "after": sorted(new),
            }
        )
    return curator_changes

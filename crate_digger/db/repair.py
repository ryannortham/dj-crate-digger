"""Preview and repair derived keys/credits; retain every track, observation and history ID."""

from __future__ import annotations

import sqlite3
from collections import defaultdict

from crate_digger.db.identity import TrackIdentity
from crate_digger.db.names import resolve
from crate_digger.db.source_identity import TracklistIdentity
from crate_digger.db.tracks import parse_credits
from crate_digger.text.normalise import clean_token


def repair(conn: sqlite3.Connection, db, apply: bool = False) -> dict:
    identity = TrackIdentity.load(conn)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    observations = defaultdict(list)
    if "track_observations" in tables:
        for r in conn.execute("SELECT * FROM track_observations"):
            observations[r["track_id"]].append((r["artist"], r["title"]))
    people = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM people")}
    prefs = {
        (r["person_id"], r["role"]): (
            r["preference"],
            dict(r).get("scope", "all_credits"),
        )
        for r in conn.execute("SELECT * FROM person_prefs")
    }
    existing = defaultdict(set)
    for r in conn.execute("SELECT * FROM track_credits"):
        existing[r["track_id"]].add((people[r["person_id"]], r["role"]))
    desired, credit_changes, targets, keys = _credit_plan(
        conn, db, identity, observations, people, existing
    )
    conflicts, moves = _preference_plan(targets, people, prefs)
    _, review_conflicts = identity.reviews(conn.execute("SELECT track_id, verdict FROM reviews"))
    sources = TracklistIdentity(list(conn.execute("SELECT * FROM tracklists")))
    collisions = []
    for t, inputs in observations.items():
        if len({db.tracks.key(conn, a, title) for a, title in inputs}) > 1:
            # Different artist credits can be compatible; a version/title collision cannot.
            from crate_digger.text.recordings import recording_title

            if len({recording_title(title) for _, title in inputs}) > 1:
                collisions.append(t)
    links = defaultdict(lambda: defaultdict(set))
    for row in conn.execute(
        "SELECT track_id, provider, url FROM track_links WHERE external_id IS NOT NULL AND url IS NOT NULL"
    ):
        links[identity.representative[row["track_id"]]][row["provider"]].add(row["url"])
    link_conflicts = [
        {"track_id": t, "provider": provider, "urls": sorted(urls)}
        for t, providers in links.items()
        for provider, urls in providers.items()
        if len(urls) > 1
    ]
    report = {
        "dry_run": not apply,
        "applied": False,
        "equivalent_tracks": [ids for ids in identity.groups.values() if len(ids) > 1],
        "owned_matches": {t: o for t, o in identity.owned.items() if t != o},
        "ambiguous_tracks": identity.ambiguous,
        "observation_collisions": collisions,
        "equivalent_tracklists": [ids for ids in sources.groups.values() if len(ids) > 1],
        "tracklist_conflicts": sources.conflicts,
        "review_conflicts": review_conflicts,
        "link_conflicts": link_conflicts,
        "preference_conflicts": conflicts,
        "preference_moves": [
            {"from_id": p, "to_name": name, "preference": pref, "role": role, "scope": scope}
            for p, name, pref, role, scope in moves
        ],
        "key_changes": len(keys),
        "credit_changes": credit_changes,
        "limitations": [
            "Legacy raw names discarded before observation storage cannot be reconstructed."
        ],
    }
    if apply:
        if conflicts or collisions:
            raise ValueError(
                "Identity repair has preference or observation conflicts; inspect identity repair --dry-run first"
            )
        _apply_repair(conn, db, keys, credit_changes, desired, moves)
        report["applied"] = True
    return report


def _credit_plan(conn, db, identity, observations, people, existing):
    known_names = {clean_token(name): name for name in people.values()}
    desired, credit_changes, targets, keys = {}, [], defaultdict(set), {}
    used_keys = set()
    for t, row in identity.tracks.items():
        inputs = observations[t] or [(row["artist"], row["title"])]
        desired[t] = {
            credit
            for artist, title in inputs
            for name, role in parse_credits(artist, title, db.tracks.preserved(conn))
            for credit in [(resolve(conn, name), role)]
        }
        desired[t] = {(known_names.get(clean_token(name), name), role) for name, role in desired[t]}
        if desired[t] != existing[t]:
            credit_changes.append(
                {"track_id": t, "before": sorted(existing[t]), "after": sorted(desired[t])}
            )
            for old, role in existing[t] - desired[t]:
                replacements = {
                    name for name, new_role in desired[t] - existing[t] if role == new_role
                }
                if old not in {name for name, _ in desired[t]}:
                    targets[old].update(replacements)
        key = db.tracks.key(conn, row["artist"], row["title"])
        if key in used_keys:
            key += f"#record:{t}"
        used_keys.add(key)
        if row["canonical_key"] != key:
            keys[t] = key
    return desired, credit_changes, targets, keys


def _preference_plan(targets, people, prefs):
    conflicts, moves = [], []
    for old, names in targets.items():
        person_id = next(p for p, name in people.items() if name == old)
        for role in ("producer", "remixer"):
            existing_pref = prefs.get((person_id, role))
            if existing_pref is None:
                continue
            preference, scope = existing_pref
            if len(names) != 1:
                conflicts.append(
                    {"person": old, "targets": sorted(names), "preference": preference}
                )
                continue
            name = next(iter(names))
            target_id = next(
                (p for p, n in people.items() if clean_token(n) == clean_token(name)), None
            )
            other = prefs.get((target_id, role))
            if other is not None and other != existing_pref:
                conflicts.append(
                    {"person": old, "target": name, "preferences": [existing_pref, other]}
                )
            else:
                moves.append((person_id, name, preference, role, scope))
    proposed = defaultdict(set)
    for _, name, preference, role, scope in moves:
        proposed[(clean_token(name), role)].add((preference, scope))
    conflicts.extend(
        {"target": name, "preferences": sorted(values)}
        for name, values in proposed.items()
        if len(values) > 1
    )
    return conflicts, moves


def _apply_repair(conn, db, keys, credit_changes, desired, moves):
    # Free old unique keys before assigning new ones. No row or reference is deleted.
    for t in keys:
        conn.execute("UPDATE tracks SET canonical_key = ? WHERE id = ?", (f"repair:{t}", t))
    for t, key in keys.items():
        conn.execute("UPDATE tracks SET canonical_key = ? WHERE id = ?", (key, t))
    for change in credit_changes:
        t = change["track_id"]
        conn.execute("DELETE FROM track_credits WHERE track_id = ?", (t,))
        for name, role in sorted(desired[t]):
            person = db.people.get_or_create(conn, name)
            if person is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO track_credits VALUES (?, ?, ?)", (t, person, role)
                )
    for old_id, name, preference, role, scope in moves:
        db.people.set_pref(conn, name, role, preference)
        target_id = db.people.find(conn, name)["id"]
        conn.execute(
            "UPDATE person_prefs SET scope=? WHERE person_id=? AND role=?",
            (scope, target_id, role),
        )
        conn.execute("DELETE FROM person_prefs WHERE person_id = ? AND role = ?", (old_id, role))
    for row in conn.execute("SELECT id FROM tracklists"):
        db.tracklists.snapshot(conn, row["id"])

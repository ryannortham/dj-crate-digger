"""Genre configuration operations; mutations use cached facts only."""

from __future__ import annotations

import json
import sqlite3

from crate_digger.db.identity import TrackIdentity
from crate_digger.genres.models import GenrePolicy, accepted_assignment, key
from crate_digger.text.validation import display_name


def read(services, *, details: bool = True) -> dict:
    from crate_digger.genres.selection import recommended_ids

    recommended = set(recommended_ids(services)) if details else set()
    with services.db.read() as conn:
        repo = services.db.genres
        buckets = [dict(r) for r in conn.execute("SELECT * FROM genre_buckets ORDER BY name_key")]
        identity = services._library_cache.catalogue(conn).identity
        counts = {}
        for row in conn.execute("SELECT * FROM genre_assignments"):
            if not accepted_assignment(row["basis"], json.loads(row["detail"])):
                continue
            counts.setdefault(row["bucket_id"], set()).add(
                identity.representative.get(row["track_id"], row["track_id"])
            )
        for row in buckets:
            row["tracks"] = len(counts.get(row["id"], set()))
        concepts = [
            dict(r)
            for r in conn.execute(
                "SELECT c.*, m.bucket_id, m.origin AS grouping_origin, e.concept_id IS NOT NULL AS excluded FROM genre_concepts c LEFT JOIN genre_memberships m ON m.concept_id=c.id LEFT JOIN genre_exclusions e ON e.concept_id=c.id ORDER BY c.name_key"
            )
        ]
        aliases = [dict(r) for r in conn.execute("SELECT * FROM genre_aliases ORDER BY alias_key")]
        parents = [
            dict(r) for r in conn.execute("SELECT * FROM genre_parents WHERE origin!='removed'")
        ]
        result = {
            "buckets": buckets,
            "concepts": concepts,
            "aliases": aliases,
            "parents": parents,
            "revision": repo.revision(conn),
        }
        if not details:
            return result

        from crate_digger.genres.learning import support

        evidence = support(services, conn, identity)
        policy = repo.policy(conn)
        for row in concepts:
            count = evidence.get(row["id"], {})
            row["recordings"] = len(count.get("recordings", []))
            row["artists"] = len(count.get("artists", []))
            row["taxonomy_supported"] = bool(
                count.get("taxonomy") or len(count.get("providers", [])) >= 2
            )
            row["ready"] = (
                row["recordings"] >= policy.minimum_recordings
                and row["artists"] >= policy.minimum_artists
                and row["taxonomy_supported"]
            )
        manifest = conn.execute(
            "SELECT id FROM genre_backfills ORDER BY id DESC LIMIT 1"
        ).fetchone()
        backfill = {}
        if manifest:
            backfill = {
                "id": manifest[0],
                "states": {
                    r["state"]: r["n"]
                    for r in conn.execute(
                        "SELECT state,count(*) n FROM genre_backfill_items WHERE manifest_id=? GROUP BY state",
                        (manifest[0],),
                    )
                },
            }
        return result | {
            "policy": policy.model_dump(),
            "backfill": backfill,
            "coverage": {
                "recordings": len(identity.groups),
                "recommended": len(recommended),
                "recommended_assigned": sum(
                    bool(repo.assignment(conn, identity.members(tid))) for tid in recommended
                ),
                "assigned": len(
                    {
                        identity.representative.get(r["track_id"], r["track_id"])
                        for r in conn.execute(
                            "SELECT a.* FROM genre_assignments a JOIN genre_buckets b ON b.id=a.bucket_id WHERE b.state='active'"
                        )
                        if accepted_assignment(r["basis"], json.loads(r["detail"]))
                    }
                ),
            },
        }


def set_value(services, resource: str, values: dict, *, remove=False, details: bool = True) -> dict:
    from crate_digger.app.connections import BusyError

    if not services.operation_lock.acquire(blocking=False):
        raise BusyError("Wait for the current operation before changing genres")
    try:
        with services.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                mutate(services.db.genres, conn, resource, values, remove)
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    "This genre name or relationship already exists, or its target no longer exists"
                ) from exc
        from crate_digger.genres.engine import recompute

        recompute(services)
        return read(services, details=details)
    finally:
        services.operation_lock.release()


def mutate(repo, conn, resource, values, remove):
    if "name" in values:
        values = values | {"name": display_name(values["name"], limit=120, label="Genre name")}
    if resource == "bucket":
        if remove:
            repo.bucket(conn, int(values["id"]), {"state": "retired"})
        else:
            repo.bucket(conn, values.get("id"), {k: v for k, v in values.items() if k != "id"})
    elif resource == "policy" and not remove:
        updated = GenrePolicy.model_validate(repo.policy(conn).model_dump() | values)
        repo.setting(conn, "genre_policy", updated.model_dump())
        repo.changed(conn, "policy", values)
    elif resource == "alias":
        if remove:
            conn.execute(
                "DELETE FROM genre_aliases WHERE alias_key=? AND scope=?",
                (key(values["name"]), values.get("scope", "")),
            )
            repo.changed(conn, "remove_alias", values)
        else:
            repo.alias(conn, values["name"], int(values["concept_id"]), values.get("scope", ""))
    elif resource == "parent":
        if remove:
            conn.execute(
                "UPDATE genre_parents SET origin='removed' WHERE child_id=? AND parent_id=?",
                (values["child_id"], values["parent_id"]),
            )
            repo.changed(conn, "remove_parent", values)
        else:
            repo.parent(conn, int(values["child_id"]), int(values["parent_id"]))
    elif resource == "group":
        if remove:
            conn.execute(
                "DELETE FROM genre_memberships WHERE concept_id=?", (values["concept_id"],)
            )
            repo.changed(conn, "remove_group", values)
        else:
            group(repo, conn, values)
    elif resource == "exclusion":
        repo.exclude(conn, values["name"], not remove)
    elif resource == "merge" and not remove:
        merge(repo, conn, int(values["source_id"]), int(values["target_id"]))
    else:
        raise ValueError("Choose bucket, policy, alias, parent, group, exclusion or merge")


def group(repo, conn, values):
    if "concept_id" in values:
        concept_id = int(values["concept_id"])
    else:
        name = values["name"].strip()
        concept_id = repo.lookup(conn).get((key(name), ""))
        if concept_id is None:
            concept_id = repo.concept(conn, name, origin="owner")
    target_id = int(values["bucket_id"])
    source = conn.execute(
        "SELECT b.id,b.name FROM genre_buckets b JOIN genre_concepts c ON c.name_key=b.name_key WHERE c.id=? AND b.state='active'",
        (concept_id,),
    ).fetchone()
    if source:
        if "concept_id" not in values and key(values["name"]) != key(source["name"]):
            raise ValueError(
                f"{values['name']} already resolves to {source['name']}; "
                f"add {source['name']} to combine genres"
            )
        if source["id"] == target_id:
            raise ValueError(f"{source['name']} is already the approved genre")
        merge(repo, conn, source["id"], target_id)
    else:
        repo.group(conn, concept_id, target_id)


def merge(repo, conn, source_id, target_id):
    vocabulary = repo.vocabulary(conn)
    if (
        source_id == target_id
        or str(source_id) not in vocabulary
        or str(target_id) not in vocabulary
    ):
        raise ValueError("Choose two different active buckets")
    conn.execute(
        "UPDATE genre_memberships SET bucket_id=?,origin='owner' WHERE bucket_id=?",
        (target_id, source_id),
    )
    conn.execute("UPDATE genre_overrides SET bucket_id=? WHERE bucket_id=?", (target_id, source_id))
    for row in conn.execute(
        "SELECT * FROM genre_assignments WHERE bucket_id=?", (source_id,)
    ).fetchall():
        detail = json.loads(row["detail"])
        detail.setdefault("bucket_merges", []).append(
            {"source_id": source_id, "target_id": target_id}
        )
        conn.execute(
            "UPDATE genre_assignments SET bucket_id=?,detail=? WHERE track_id=?",
            (target_id, json.dumps(detail), row["track_id"]),
        )
    conn.execute("UPDATE genre_buckets SET state='retired' WHERE id=?", (source_id,))
    repo.changed(conn, "merge", {"source_id": source_id, "target_id": target_id})


def import_profile(services, profile: dict) -> dict:
    """Explicit profile import is user data; new installs receive no prescribed buckets."""
    names = profile.get("active_seed_buckets", [])
    exclusions = profile.get("source_only_concepts", [])
    organisational = profile.get("organisational_buckets", [])
    if not isinstance(organisational, list) or any(not isinstance(v, str) for v in organisational):
        raise ValueError("organisational_buckets must be a list of bucket names")
    if (
        not isinstance(names, list)
        or not isinstance(exclusions, list)
        or any(not isinstance(v, str) for v in [*names, *exclusions])
    ):
        raise ValueError("Profile requires active_seed_buckets and source_only_concepts lists")
    if len(names) > 254 or {key(v) for v in names} & {key(v) for v in exclusions}:
        raise ValueError("Use at most 254 buckets, distinct from source-only concepts")
    from crate_digger.app.connections import BusyError

    if not services.operation_lock.acquire(blocking=False):
        raise BusyError("Wait for the current operation before importing genres")
    try:
        with services.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            repo = services.db.genres
            for name in names:
                if not conn.execute(
                    "SELECT 1 FROM genre_buckets WHERE name_key=?", (key(name),)
                ).fetchone():
                    repo.bucket(
                        conn,
                        None,
                        {
                            "name": name,
                            "kind": "organisational" if name in organisational else "musical",
                        },
                    )
            for name in exclusions:
                repo.exclude(conn, name)
        from crate_digger.genres.engine import recompute

        recompute(services)
        return read(services)
    finally:
        services.operation_lock.release()


def detail(services, track_id, identity=None) -> dict | None:
    with services.db.read() as conn:
        identity = identity or TrackIdentity.load(conn)
        if track_id not in identity.representative:
            raise KeyError("Track not found")
        return detail_for_members(services, conn, identity.members(track_id))


def detail_for_members(services, conn, members):
    result = services.db.genres.assignment(conn, members)
    if result is None:
        return None
    observations = services.db.genres.observations(
        conn, members, {p.name for p in services.providers()}
    )
    return result | {"observations": observations}

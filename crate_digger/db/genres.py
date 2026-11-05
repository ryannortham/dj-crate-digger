"""Personal genre vocabulary, raw observations and retained assignments."""

from __future__ import annotations

import json

from crate_digger.genres import retries
from crate_digger.genres.models import (
    MIN_TRACK_CONFIDENCE,
    BucketInput,
    GenrePolicy,
    accepted_assignment,
    key,
    serial,
)
from crate_digger.text.timeutil import now


class GenreRepository:
    def revision(self, conn) -> int:
        row = conn.execute("SELECT value FROM settings WHERE key='genre_revision'").fetchone()
        return int(json.loads(row[0])) if row else 0

    def policy(self, conn) -> GenrePolicy:
        row = conn.execute("SELECT value FROM settings WHERE key='genre_policy'").fetchone()
        return GenrePolicy.model_validate(json.loads(row[0]) if row else {})

    def setting(self, conn, name, value):
        conn.execute(
            "INSERT INTO settings VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (name, serial(value), now()),
        )

    def changed(self, conn, action, detail):
        self.setting(conn, "genre_revision", self.revision(conn) + 1)
        conn.execute(
            "INSERT INTO genre_history(action,detail,recorded_at) VALUES (?,?,?)",
            (action, serial(detail), now()),
        )

    def concept(self, conn, name, *, kind="candidate", origin="observed") -> int:
        name = name.strip()
        if not name or len(name) > 120:
            raise ValueError("Genre names must contain 1–120 characters")
        conn.execute(
            "INSERT INTO genre_concepts(name,name_key,kind,origin) VALUES (?,?,?,?) ON CONFLICT(name_key) DO NOTHING",
            (name, key(name), kind, origin),
        )
        return conn.execute(
            "SELECT id FROM genre_concepts WHERE name_key=?", (key(name),)
        ).fetchone()[0]

    def bucket(self, conn, bucket_id, values: dict, *, origin="owner") -> int:
        if bucket_id is None:
            item = BucketInput.model_validate(values)
            existing = conn.execute(
                "SELECT id,state FROM genre_buckets WHERE name_key=?", (key(item.name),)
            ).fetchone()
            if existing:
                if existing["state"] == "active":
                    raise ValueError("This genre already exists")
                return self.bucket(
                    conn, existing["id"], values | {"state": item.state}, origin=origin
                )
            if item.state == "active" and len(self.vocabulary(conn)) >= 254:
                raise ValueError("Use at most 254 active filtering buckets")
            if not key(item.name):
                raise ValueError("Enter a genre name")
            mapped = conn.execute(
                "SELECT b.name FROM genre_memberships m JOIN genre_buckets b ON b.id=m.bucket_id WHERE m.concept_id=? AND b.state='active'",
                (self.lookup(conn).get((key(item.name), "")),),
            ).fetchone()
            if mapped:
                raise ValueError(f"{item.name} already resolves to {mapped['name']}")
            concept = self.concept(conn, item.name, kind="style", origin=origin)
            if self.excluded(conn, concept):
                raise ValueError(
                    "This concept is source-only; remove its exclusion before making a bucket"
                )
            cur = conn.execute(
                "INSERT INTO genre_buckets(name,name_key,state,kind,origin,updated_at) VALUES (?,?,?,?,?,?)",
                (
                    item.name.strip(),
                    key(item.name),
                    item.state,
                    item.kind,
                    origin,
                    now(),
                ),
            )
            bucket_id = cur.lastrowid
            conn.execute("UPDATE genre_concepts SET kind='style' WHERE id=?", (concept,))
            conn.execute(
                "INSERT INTO genre_memberships VALUES (?,?,?) ON CONFLICT(concept_id) DO UPDATE SET bucket_id=excluded.bucket_id,origin=excluded.origin",
                (concept, bucket_id, origin),
            )
        else:
            old = conn.execute("SELECT * FROM genre_buckets WHERE id=?", (bucket_id,)).fetchone()
            if old is None:
                raise KeyError("Genre bucket not found")
            item = BucketInput.model_validate(
                {k: old[k] for k in BucketInput.model_fields} | values
            )
            if not key(item.name):
                raise ValueError("Enter a genre name")
            if (
                item.state == "active"
                and conn.execute(
                    "SELECT 1 FROM genre_concepts c JOIN genre_exclusions e ON e.concept_id=c.id WHERE c.name_key=?",
                    (key(item.name),),
                ).fetchone()
            ):
                raise ValueError(
                    "This concept is source-only; remove its exclusion before restoring its bucket"
                )
            if (
                old["state"] != "active"
                and item.state == "active"
                and len(self.vocabulary(conn)) >= 254
            ):
                raise ValueError("Use at most 254 active filtering buckets")
            mapped = conn.execute(
                "SELECT b.id,b.name FROM genre_memberships m JOIN genre_buckets b ON b.id=m.bucket_id WHERE m.concept_id=? AND b.state='active'",
                (self.lookup(conn).get((key(item.name), "")),),
            ).fetchone()
            if item.state == "active" and mapped and mapped["id"] != bucket_id:
                raise ValueError(f"{item.name} already resolves to {mapped['name']}")
            if (
                item.state == "retired"
                and conn.execute(
                    "SELECT 1 FROM genre_overrides WHERE bucket_id=?", (bucket_id,)
                ).fetchone()
            ):
                raise ValueError(
                    "Replace or clear this bucket's track overrides before retiring it"
                )
            conn.execute(
                "UPDATE genre_buckets SET name=?,name_key=?,state=?,kind=?,updated_at=? WHERE id=?",
                (
                    item.name.strip(),
                    key(item.name),
                    item.state,
                    item.kind,
                    now(),
                    bucket_id,
                ),
            )
            if old["name_key"] != key(item.name) or (
                old["state"] != "active" and item.state == "active"
            ):
                concept = self.concept(conn, item.name, kind="style", origin=origin)
                conn.execute(
                    "INSERT INTO genre_memberships VALUES (?,?,?) ON CONFLICT(concept_id) DO UPDATE SET bucket_id=excluded.bucket_id,origin=excluded.origin",
                    (concept, bucket_id, origin),
                )
        self.changed(conn, "bucket", {"id": bucket_id, **item.model_dump()})
        return bucket_id

    def excluded(self, conn, concept_id) -> bool:
        return bool(
            conn.execute(
                "SELECT 1 FROM genre_exclusions WHERE concept_id=?", (concept_id,)
            ).fetchone()
        )

    def alias(self, conn, name, concept_id, scope="", *, record=True):
        self._concept_exists(conn, concept_id)
        if not key(name):
            raise ValueError("Enter an alias")
        direct = conn.execute(
            "SELECT id FROM genre_concepts WHERE name_key=?", (key(name),)
        ).fetchone()
        if (
            not scope
            and direct
            and direct[0] != concept_id
            and conn.execute(
                "SELECT 1 FROM genre_buckets WHERE name_key=? AND state='active'", (key(name),)
            ).fetchone()
        ):
            raise ValueError("This is an approved genre; add it as a variant to combine genres")
        if direct and self.excluded(conn, direct[0]) and not self.excluded(conn, concept_id):
            raise ValueError(
                "Remove the source-only exclusion before linking this name to an output concept"
            )
        existing = conn.execute(
            "SELECT concept_id FROM genre_aliases WHERE alias_key=? AND scope=?", (key(name), scope)
        ).fetchone()
        if existing and existing[0] != concept_id:
            raise ValueError(
                "This name already identifies another concept; group buckets instead of declaring a false alias"
            )
        conn.execute(
            "INSERT INTO genre_aliases VALUES (?,?,?,'owner') ON CONFLICT(alias_key,scope) DO NOTHING",
            (key(name), scope, concept_id),
        )
        if record:
            self.changed(conn, "alias", {"name": name, "concept_id": concept_id, "scope": scope})

    def parent(self, conn, child_id, parent_id):
        self._concept_exists(conn, child_id)
        self._concept_exists(conn, parent_id)
        cycle = conn.execute(
            "WITH RECURSIVE ancestors(id) AS (SELECT ? UNION SELECT p.parent_id FROM genre_parents p JOIN ancestors a ON p.child_id=a.id WHERE p.origin!='removed') SELECT 1 FROM ancestors WHERE id=?",
            (parent_id, child_id),
        ).fetchone()
        if cycle:
            raise ValueError("Genre parent relationships must not contain cycles")
        conn.execute(
            "INSERT INTO genre_parents VALUES (?,?,'owner') ON CONFLICT(child_id,parent_id) DO UPDATE SET origin='owner'",
            (child_id, parent_id),
        )
        self.changed(conn, "parent", {"child_id": child_id, "parent_id": parent_id})

    def group(self, conn, concept_id, bucket_id):
        self._concept_exists(conn, concept_id)
        if self.excluded(conn, concept_id):
            raise ValueError(
                "Source-only concepts require interpretation, not unconditional grouping"
            )
        if not conn.execute(
            "SELECT 1 FROM genre_buckets WHERE id=? AND state='active'", (bucket_id,)
        ).fetchone():
            raise ValueError("Choose an active bucket")
        conn.execute(
            "INSERT INTO genre_memberships VALUES (?,?,'owner') ON CONFLICT(concept_id) DO UPDATE SET bucket_id=excluded.bucket_id,origin='owner'",
            (concept_id, bucket_id),
        )
        self.changed(conn, "group", {"concept_id": concept_id, "bucket_id": bucket_id})

    def exclude(self, conn, name, excluded=True):
        alias = conn.execute(
            "SELECT concept_id FROM genre_aliases WHERE alias_key=? AND scope=''", (key(name),)
        ).fetchone()
        cid = alias[0] if alias else self.concept(conn, name, origin="owner")
        membership = conn.execute(
            "SELECT bucket_id FROM genre_memberships WHERE concept_id=?", (cid,)
        ).fetchone()
        if excluded and membership:
            bucket = conn.execute(
                "SELECT state FROM genre_buckets WHERE id=?", (membership[0],)
            ).fetchone()
            if bucket and bucket[0] == "active":
                raise ValueError(
                    "Retire or regroup this active bucket before making its concept source-only"
                )
        if excluded:
            conn.execute("INSERT INTO genre_exclusions VALUES (?) ON CONFLICT DO NOTHING", (cid,))
        else:
            conn.execute("DELETE FROM genre_exclusions WHERE concept_id=?", (cid,))
        self.changed(conn, "exclusion", {"name": name, "excluded": excluded})

    def _concept_exists(self, conn, concept_id):
        if not conn.execute("SELECT 1 FROM genre_concepts WHERE id=?", (concept_id,)).fetchone():
            raise KeyError("Genre concept not found")

    def vocabulary(self, conn) -> dict:
        return {
            str(r["id"]): dict(r)
            for r in conn.execute("SELECT * FROM genre_buckets WHERE state='active' ORDER BY id")
        }

    def lookup(self, conn) -> dict:
        direct = {
            (r["name_key"], ""): r["id"]
            for r in conn.execute("SELECT id,name_key FROM genre_concepts")
        }
        direct.update(
            {
                (r["alias_key"], r["scope"]): r["concept_id"]
                for r in conn.execute("SELECT * FROM genre_aliases")
            }
        )
        return direct

    def memberships(self, conn) -> dict:
        return {
            r["concept_id"]: str(r["bucket_id"])
            for r in conn.execute(
                "SELECT m.* FROM genre_memberships m JOIN genre_buckets b ON b.id=m.bucket_id WHERE b.state='active'"
            )
            if not self.excluded(conn, r["concept_id"])
        }

    def accepted(self, conn, track_id, provider):
        return bool(
            conn.execute(
                "SELECT 1 FROM track_links l JOIN tracks t ON t.id=l.track_id WHERE l.track_id=? AND l.provider=? AND l.external_id IS NOT NULL AND json_extract(l.evidence,'$.candidate.external_id')=l.external_id AND json_extract(l.evidence,'$.target.artist')=t.artist AND json_extract(l.evidence,'$.target.title')=t.title AND json_extract(l.evidence,'$.method') IS NOT NULL",
                (track_id, provider),
            ).fetchone()
        )

    def observations(self, conn, members: list[int], providers: set[str]) -> list[dict]:
        rows = conn.execute(
            "SELECT o.*, l.evidence AS link_evidence, t.artist AS target_artist, t.title AS target_title FROM genre_observations o JOIN track_links l ON l.track_id=o.track_id AND l.provider=o.provider AND l.external_id=o.external_id JOIN tracks t ON t.id=o.track_id WHERE o.track_id IN (SELECT value FROM json_each(?))",
            (serial(members),),
        )
        seen, result = set(), []
        for row in rows:
            evidence = json.loads(row["link_evidence"] or "{}")
            target = evidence.get("target", {})
            if (
                not evidence.get("method")
                or evidence.get("candidate", {}).get("external_id") != row["external_id"]
                or target.get("artist") != row["target_artist"]
                or target.get("title") != row["target_title"]
            ):
                continue
            token = (row["provider"], row["external_id"])
            if row["provider"] not in providers or token in seen:
                continue
            seen.add(token)
            result.append(
                {
                    k: row[k]
                    for k in ("track_id", "provider", "external_id", "priority", "observed_at")
                }
                | {"terms": json.loads(row["terms"]), "verified": True}
            )
        return result

    def observe(self, conn, track_id, provider, external_id, terms, priority=0):
        current = conn.execute(
            "SELECT external_id FROM track_links WHERE track_id=? AND provider=?",
            (track_id, provider),
        ).fetchone()
        if not current or current[0] != external_id:
            return False
        conn.execute(
            "INSERT INTO genre_observations VALUES (?,?,?,?,?,?) ON CONFLICT(track_id,provider) DO UPDATE SET external_id=excluded.external_id, terms=excluded.terms,priority=excluded.priority,observed_at=excluded.observed_at",
            (track_id, provider, external_id, serial(terms), priority, now()),
        )
        for term in terms:
            if not isinstance(term.get("name"), str) or not 1 <= len(term["name"].strip()) <= 120:
                continue
            cid = self.concept(conn, term["name"])
            if term.get("parent"):
                parent = self.concept(conn, term["parent"])
                cycle = conn.execute(
                    "WITH RECURSIVE ancestors(id) AS (SELECT ? UNION SELECT p.parent_id FROM genre_parents p JOIN ancestors a ON p.child_id=a.id WHERE p.origin!='removed') SELECT 1 FROM ancestors WHERE id=?",
                    (parent, cid),
                ).fetchone()
                if not cycle:
                    conn.execute(
                        "INSERT INTO genre_parents VALUES (?,?,'provider') ON CONFLICT DO NOTHING",
                        (cid, parent),
                    )
        return True

    def attempt(self, conn, track_id, provider, outcome, error=None):
        conn.execute(
            "INSERT INTO genre_attempts VALUES (?,?,?,?,?) ON CONFLICT(track_id,provider) DO UPDATE SET outcome=excluded.outcome,error=excluded.error,checked_at=excluded.checked_at",
            (track_id, provider, outcome, error, now()),
        )

    def assignment(self, conn, members):
        overrides = {
            r[0]
            for r in conn.execute(
                "SELECT bucket_id FROM genre_overrides WHERE track_id IN (SELECT value FROM json_each(?))",
                (serial(members),),
            )
        }
        if len(overrides) > 1:
            return None
        rows = conn.execute(
            "SELECT a.*, b.name,b.kind,b.state FROM genre_assignments a JOIN genre_buckets b ON b.id=a.bucket_id WHERE a.track_id IN (SELECT value FROM json_each(?)) ORDER BY a.updated_at DESC",
            (serial(members),),
        )
        row = next(
            (
                r
                for r in rows
                if r["state"] == "active"
                and accepted_assignment(r["basis"], json.loads(r["detail"]))
            ),
            None,
        )
        if not row:
            return None
        return {
            "id": row["bucket_id"],
            "label": row["name"],
            "basis": row["basis"],
            "kind": row["kind"],
            "updated_at": row["updated_at"],
            "revision": row["revision"],
            **json.loads(row["detail"]),
        }

    def assign(self, conn, members, bucket_id, basis, detail):
        if str(bucket_id) not in self.vocabulary(conn):
            raise ValueError("Assignments require an active bucket")
        if not accepted_assignment(basis, detail):
            raise ValueError(
                f"Inferred genres require more than {MIN_TRACK_CONFIDENCE:.0%} confidence"
            )
        conn.executemany(
            "INSERT INTO genre_assignments VALUES (?,?,?,?,?,?) ON CONFLICT(track_id) DO UPDATE SET bucket_id=excluded.bucket_id,basis=excluded.basis,detail=excluded.detail,revision=excluded.revision,updated_at=excluded.updated_at",
            [
                (tid, int(bucket_id), basis, serial(detail), self.revision(conn), now())
                for tid in members
            ],
        )
        retries.clear(conn, members)

    def override(self, conn, members, bucket_id):
        conn.execute(
            "DELETE FROM genre_overrides WHERE track_id IN (SELECT value FROM json_each(?))",
            (serial(members),),
        )
        conn.execute(
            "DELETE FROM genre_assignments WHERE basis='override' AND track_id IN (SELECT value FROM json_each(?))",
            (serial(members),),
        )
        if bucket_id is not None:
            if str(bucket_id) not in self.vocabulary(conn):
                raise ValueError("Choose an active bucket")
            conn.executemany(
                "INSERT INTO genre_overrides VALUES (?,?,?)",
                [(tid, bucket_id, now()) for tid in members],
            )
        self.changed(conn, "override", {"members": members, "bucket_id": bucket_id})

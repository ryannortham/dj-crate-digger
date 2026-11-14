"""Rehearsed local-to-remote transitions with an atomic database-owned adapter override."""

from __future__ import annotations

import sqlite3
from uuid import uuid4

from crate_digger.collection.host_protocol import Snapshot
from crate_digger.collection.sync import replace_read
from crate_digger.text.timeutil import now


def _transition(hosts, conn, local: str, connection: str, snapshot: Snapshot):
    host = conn.execute("SELECT * FROM collection_hosts WHERE id=?", (connection,)).fetchone()
    if (
        host is None
        or host["status"] not in {"registered", "connected"}
        or not host["tested_address"]
    ):
        raise ValueError("Test the host address before migrating")
    conn.execute(
        "UPDATE collection_hosts SET status='connected',address=tested_address WHERE id=?",
        (connection,),
    )
    conn.execute(
        "DELETE FROM collection_instances WHERE host_id=? AND collection_id=? "
        "AND last_capture IS NULL AND replaces_plugin IS NULL",
        (snapshot.host_id, snapshot.collection_id),
    )
    existing = conn.execute(
        "SELECT 1 FROM collection_instances WHERE id=? OR (host_id=? AND collection_id=?)",
        (local, snapshot.host_id, snapshot.collection_id),
    ).fetchone()
    if existing:
        raise ValueError(
            "This library already has a remote mapping; do not enable both representations"
        )
    old = conn.execute(
        "SELECT library_id FROM listening_sources WHERE collection=?", (local,)
    ).fetchone()
    namespaces = {
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT library_id FROM listening_entries WHERE collection=?", (local,)
        )
    }
    if len(namespaces) > 1:
        raise ValueError(
            "Multiple historical namespaces require an explicit reconciliation before migration"
        )
    previous = old[0] if old else next(iter(namespaces), None)
    conn.execute(
        "INSERT INTO collection_instances(id,connection_id,host_id,collection_id,label,replaces_plugin) "
        "VALUES(?,?,?,?,?,?)",
        (local, connection, snapshot.host_id, snapshot.collection_id, local, local),
    )
    conn.execute(
        "UPDATE listening_entries SET library_id=? WHERE collection=?",
        (snapshot.collection_id, local),
    )
    conn.execute(
        "UPDATE listening_sources SET library_id=? WHERE collection=?",
        (snapshot.collection_id, local),
    )
    read = snapshot.collection_read(local, snapshot.host_id, snapshot.collection_id)
    count, history = replace_read(hosts.db, conn, local, read, hosts.services.config.library)
    # No config file write: the override and imported data commit in this same transaction.
    hosts.db.owned.apply(conn, hosts.services.config.enabled_collections())
    return {"instance_id": local, "previous_library": previous, "tracks": count, "history": history}


def migrate(hosts, local: str, connection: str, collection: str, dry_run: bool = True) -> dict:
    if local not in hosts.services.config.enabled_collections():
        raise ValueError("Select an existing enabled local collection to migrate")
    from uuid import UUID

    UUID(collection)
    host = hosts._host(connection)
    if host["status"] not in {"registered", "connected"} or not host["tested_address"]:
        raise ValueError("Test the host address before migrating")
    snapshot = Snapshot.model_validate(
        hosts._request(
            host, f"/v1/collections/{collection}/snapshot", address=host["tested_address"]
        )
    )
    snapshot.collection_read(local, host["host_id"], collection)
    if not hosts.services.operation_lock.acquire(blocking=False):
        raise ValueError("Wait for the current operation before migrating a collection")
    try:
        with hosts.db.read() as source, sqlite3.connect(":memory:") as rehearsal:
            source.backup(rehearsal)
            rehearsal.row_factory = sqlite3.Row
            rehearsal.execute("PRAGMA foreign_keys=ON")
            result = _transition(hosts, rehearsal, local, connection, snapshot)
            if rehearsal.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Migration rehearsal failed its integrity checks")
        if dry_run:
            return result | {"applied": False}
        backup = hosts.db.path.with_name(
            hosts.db.path.name + f".before-collection-host-{uuid4().hex[:8]}"
        )
        with hosts.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            with hosts.db.read() as source, sqlite3.connect(backup) as destination:
                source.backup(destination)
            backup.chmod(0o600)
            result = _transition(hosts, conn, local, connection, snapshot)
            conn.execute(
                "INSERT INTO collection_host_migrations VALUES(?,?,?,?)",
                (local, result["previous_library"], str(backup), now()),
            )
        return result | {"applied": True, "backup": str(backup)}
    finally:
        hosts.services.operation_lock.release()


def rollback(hosts, instance: str) -> dict:
    """Restore adapter/namespace, retaining subsequent reviews, downloads and track identities."""
    with hosts.services.operation_lock, hosts.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM collection_host_migrations WHERE instance_id=?", (instance,)
        ).fetchone()
        if row is None:
            raise ValueError("No migration to roll back for this collection")
        if row["previous_library"]:
            conn.execute(
                "UPDATE listening_entries SET library_id=? WHERE collection=?",
                (row["previous_library"], instance),
            )
            conn.execute(
                "UPDATE listening_sources SET library_id=? WHERE collection=?",
                (row["previous_library"], instance),
            )
        conn.execute("DELETE FROM collection_instances WHERE id=?", (instance,))
        conn.execute("DELETE FROM collection_host_migrations WHERE instance_id=?", (instance,))
    return {"instance_id": instance, "adapter": "local", "backup": row["backup"]}

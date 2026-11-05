"""Atomic acquisition records and bounded, durable replay events."""

import json

from crate_digger.text.timeutil import now

ACTIVE = ("queued", "running", "blocked")


def decode(row):
    result = dict(row)
    result["detail"] = json.loads(result["detail"])
    return result


def get(conn, job_id):
    row = conn.execute(
        "SELECT d.*,t.artist,t.title FROM download_jobs d JOIN tracks t ON t.id=d.track_id WHERE d.id=?",
        (job_id,),
    ).fetchone()
    if row is None:
        raise KeyError("Download not found")
    return decode(row)


def event(conn, job):
    conn.execute(
        "INSERT INTO download_events(job_id,revision,payload,recorded_at) VALUES(?,?,?,?)",
        (job["id"], job["revision"], json.dumps(job), now()),
    )
    conn.execute(
        "DELETE FROM download_events WHERE sequence <= (SELECT COALESCE(MAX(sequence),0)-10000 FROM download_events)"
    )


def change(conn, job_id, *, status=None, stage=None, detail=None, error=None):
    job = get(conn, job_id)
    updated = job["detail"] | (detail or {})
    target = status or job["status"]
    finished = now() if target in ("succeeded", "failed", "cancelled") else None
    conn.execute(
        "UPDATE download_jobs SET status=?,stage=?,detail=?,error=?,revision=revision+1,updated_at=?,finished_at=? WHERE id=?",
        (target, stage or job["stage"], json.dumps(updated), error, now(), finished, job_id),
    )
    job = get(conn, job_id)
    event(conn, job)
    return job


def snapshot(conn):
    rows = conn.execute(
        "SELECT d.*,t.artist,t.title FROM download_jobs d JOIN tracks t ON t.id=d.track_id "
        "WHERE d.status IN ('queued','running','blocked') OR d.id IN ("
        "SELECT id FROM download_jobs WHERE status NOT IN ('queued','running','blocked') "
        "ORDER BY created_at DESC,rowid DESC LIMIT 100) ORDER BY d.created_at DESC,d.id DESC"
    )
    jobs = [decode(r) for r in rows]
    seq = conn.execute("SELECT COALESCE(MAX(sequence),0) FROM download_events").fetchone()[0]
    epoch = conn.execute("SELECT value FROM download_epoch").fetchone()[0]
    return {"jobs": jobs, "cursor": f"{epoch}:{seq}"}


def replay(conn, cursor):
    epoch = conn.execute("SELECT value FROM download_epoch").fetchone()[0]
    earliest, latest = conn.execute(
        "SELECT MIN(sequence),MAX(sequence) FROM download_events"
    ).fetchone()
    try:
        old_epoch, number = cursor.split(":")
        number = int(number)
    except (ValueError, AttributeError):
        return None
    if old_epoch != epoch or number < 0 or number > (latest or 0) or number < (earliest or 1) - 1:
        return None
    return [
        {"job": json.loads(r["payload"]), "cursor": f"{epoch}:{r['sequence']}"}
        for r in conn.execute(
            "SELECT * FROM download_events WHERE sequence>? ORDER BY sequence", (number,)
        )
    ]

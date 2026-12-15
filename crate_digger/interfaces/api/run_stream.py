"""Read-only SSE delivery from committed, redacted run records."""

from __future__ import annotations

import json
from time import monotonic

import anyio


def frame(run: dict, after: int, *, snapshot: bool = False) -> tuple[str, int]:
    events = run.get("events", [])
    sequence = (run.get("progress") or {}).get("sequence", events[-1]["sequence"] if events else 0)
    earliest = events[0]["sequence"] if events else sequence + 1
    reset = after == 0 or after > sequence or after < earliest - 1
    data = run | {"events": events if reset else [e for e in events if e["sequence"] > after]}
    kind = (
        "complete"
        if run["status"] != "running"
        else "snapshot"
        if snapshot or reset
        else "progress"
    )
    return (
        f"id: {sequence}\nevent: {kind}\ndata: {json.dumps({'run': data, 'reset': reset})}\n\n",
        sequence,
    )


async def events(runner, initial: dict, after: int, request, *, version: int | None = None):
    run = initial
    if version is None:
        version = runner.run_version(run["id"]) if hasattr(runner, "run_version") else 0
    message, sequence = frame(run, after, snapshot=True)
    yield message
    heartbeat = monotonic()
    while run["status"] == "running":
        if hasattr(runner, "wait_for_update"):
            version = await anyio.to_thread.run_sync(
                runner.wait_for_update, run["id"], version, 0.5
            )
        else:
            await anyio.sleep(0.5)
        if await request.is_disconnected():
            return
        run = await anyio.to_thread.run_sync(runner.show, run["id"])
        latest = (run.get("progress") or {}).get("sequence", 0)
        if latest != sequence or run["status"] != "running":
            message, sequence = frame(run, sequence)
            yield message
            heartbeat = monotonic()
        elif monotonic() - heartbeat >= 15:
            yield ": heartbeat\n\n"
            heartbeat = monotonic()

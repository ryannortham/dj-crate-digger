"""Copy-first reader plugins. Source files are never opened by vendor libraries."""

import hashlib
import shutil
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from collection_host.wire import History, Source, Track


def fingerprint(path):
    if not path.exists():
        return None
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (
        after.st_size,
        after.st_mtime_ns,
        after.st_ino,
    ):
        raise RuntimeError("source changed during capture")
    return (after.st_size, after.st_mtime_ns, digest.hexdigest())


def copy_stable(original, directory, max_bytes):
    paths = [original, original.with_name(original.name + "-wal")]
    if sum(p.stat().st_size for p in paths if p.exists()) > max_bytes:
        raise RuntimeError("source size limit exceeded")
    before = [fingerprint(p) for p in paths]
    for path in paths:
        if path.exists():
            shutil.copyfile(path, directory / path.name)
    after = [fingerprint(p) for p in paths]
    copied = [fingerprint(directory / p.name) for p in paths]
    if before != after or any(
        (a is None) != (b is None) or (a and (a[0], a[2]) != (b[0], b[2]))
        for a, b in zip(before, copied, strict=True)
    ):
        raise RuntimeError("source changed during capture")
    return directory / original.name


class RekordboxReader:
    capabilities = ["genre", "bpm", "key", "year", "date_added", "play_count", "rating", "history"]

    @staticmethod
    def available(config):
        return (Path(config["path"]) / "master.db").is_file()

    @staticmethod
    def read(config, limits):
        from collection_host.integrations.rekordbox import (
            parse_history,
            parse_master_db,
            validate_copy,
        )

        root = Path(config["path"])
        primary = root / "master.db"
        candidates = [primary]
        if config.get("allow_fallback", False):
            candidates += sorted(root.glob("master.backup*.db"), reverse=True)
        for original in candidates:
            try:
                with tempfile.TemporaryDirectory(prefix="collection-capture-") as staging:
                    modified_at = datetime.fromtimestamp(original.stat().st_mtime, UTC).isoformat()
                    copy = copy_stable(original, Path(staging), limits["source_bytes"])
                    validate_copy(copy)
                    # Both queries read the same isolated copy; no source is reopened.
                    tracks = [
                        Track.model_validate(asdict(t) | {"credits": [list(c) for c in t.credits]})
                        for t in parse_master_db(copy)
                        if t.artist.strip().casefold() not in {"loopmasters", "rekordbox"}
                        and (t.genre or "").strip().casefold() != "loop samples"
                    ]
                    history = [History.model_validate(asdict(h)) for h in parse_history(copy)]
                    return (
                        tracks,
                        history,
                        Source(
                            description=original.name,
                            modified_at=modified_at,
                            fallback=original != primary,
                        ),
                    )
            except Exception:
                if original == candidates[-1]:
                    raise RuntimeError("rekordbox source unavailable or inconsistent") from None
        raise RuntimeError("rekordbox source unavailable")


class FixtureReader:
    """Second-app extension example, enabled only by local protected configuration."""

    capabilities = []

    @staticmethod
    def available(config):
        return True

    @staticmethod
    def read(config, limits):
        return (
            [Track.model_validate(t) for t in config.get("tracks", [])],
            None,
            Source(description="fixture", modified_at=None, fallback=False),
        )


READERS = {"rekordbox": RekordboxReader, "fixture": FixtureReader}

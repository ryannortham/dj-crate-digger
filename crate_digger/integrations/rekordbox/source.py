"""Choosing the rekordbox library to read: a healthy copy of master.db, or the XML export."""

from __future__ import annotations

import contextlib
import io
import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from crate_digger.integrations.rekordbox.plugin import RekordboxConfig


# rekordbox keeps playlist metadata beside master.db; pyrekordbox warns when a copy lacks it.
SIDECARS = ("masterPlaylists6.xml",)


def _master_db_passes_check(path: Path) -> bool:
    try:
        from pyrekordbox import Rekordbox6Database
        from sqlalchemy import text

        # pyrekordbox sets its own level on import, so this must follow the import.
        logging.getLogger("pyrekordbox").setLevel(logging.ERROR)
        with contextlib.redirect_stdout(io.StringIO()):
            database = Rekordbox6Database(path=str(path), db_dir=str(path.parent))
        try:
            return database.session.execute(text("PRAGMA quick_check")).scalar() == "ok"
        finally:
            database.close()
    except Exception:
        return False


def select_rekordbox_source(config: RekordboxConfig) -> tuple[str, Path, Path]:
    """Return (kind, readable copy or file, original) for the newest healthy library.

    Databases are copied before opening so the originals are never opened at all.
    """
    if config.mode != "xml":
        candidates = [config.db_dir / "master.db", *config.db_dir.glob("master.backup*.db")]
        existing = [path for path in candidates if path.is_file()]
        for original in sorted(existing, key=lambda path: path.stat().st_mtime, reverse=True):
            copy = config.copy_dir / original.name
            copy.parent.mkdir(parents=True, exist_ok=True)
            # Include a committed WAL when present; reject a moving snapshot rather than
            # reading a main file from one instant and a WAL from another.
            paths = [original, original.with_name(original.name + "-wal")]
            before = [
                (p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else None for p in paths
            ]
            shutil.copy2(original, copy)
            wal = paths[1]
            target_wal = copy.with_name(copy.name + "-wal")
            if wal.exists():
                shutil.copy2(wal, target_wal)
            else:
                target_wal.unlink(missing_ok=True)
            copy.with_name(copy.name + "-shm").unlink(missing_ok=True)
            after = [
                (p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else None for p in paths
            ]
            if before != after:
                continue
            for name in SIDECARS:
                if (sidecar := config.db_dir / name).is_file():
                    shutil.copy2(sidecar, config.copy_dir / name)
            if _master_db_passes_check(copy):
                return "master_db", copy, original
        if config.mode == "master_db":
            raise FileNotFoundError(f"No readable rekordbox database in {config.db_dir}")
    if config.xml_path.is_file():
        return "xml", config.xml_path, config.xml_path
    raise FileNotFoundError(
        f"No rekordbox database in {config.db_dir} and no XML at {config.xml_path}"
    )

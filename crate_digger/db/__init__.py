"""SQLite storage with numbered migrations tracked by PRAGMA user_version."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from crate_digger.db.crates import CrateRepository
from crate_digger.db.feeds import FeedRepository
from crate_digger.db.judgements import JudgementRepository
from crate_digger.db.links import LinkRepository
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.db.owned import OwnedRepository
from crate_digger.db.people import PeopleRepository
from crate_digger.db.reviews import ReviewRepository
from crate_digger.db.runs import RunRepository
from crate_digger.db.settings import SettingsRepository
from crate_digger.db.signals import SignalRepository
from crate_digger.db.tracklists import TracklistRepository
from crate_digger.db.tracks import TrackRepository
from crate_digger.db.traits import TraitRepository


class Database:
    def __init__(self, path: Path, preserved_duos: Sequence[str] = ()):
        self.path = Path(path)
        self.people = PeopleRepository()
        self.tracks = TrackRepository(self.people, preserved_duos)
        self.owned = OwnedRepository()
        self.links = LinkRepository()
        self.feeds = FeedRepository()
        self.signals = SignalRepository()
        self.tracklists = TracklistRepository(self.people, self.tracks, self.signals)
        self.reviews = ReviewRepository()
        self.crates = CrateRepository()
        self.traits = TraitRepository()
        self.judgements = JudgementRepository()
        self.settings = SettingsRepository()
        self.runs = RunRepository()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection whose work commits on success and rolls back on error."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """Read existing storage without creation, migration or accidental writes."""
        conn = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        try:
            conn.execute("BEGIN")
            yield conn
        finally:
            conn.close()

    def migrate(self) -> int:
        """Apply pending migrations in order and return the resulting schema version."""
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise RuntimeError(
                    f"{self.path} has schema {version}, newer than this code knows; "
                    "databases from before the clean slate are not supported"
                )
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;")
            return len(MIGRATIONS)

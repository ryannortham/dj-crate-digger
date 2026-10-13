import sqlite3
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from crate_digger.db import Database


class BaseRepository:
    def __init__(self, db: "Database"):
        self.db = db

    def connect(self) -> AbstractContextManager[sqlite3.Connection]:
        return self.db.connect()

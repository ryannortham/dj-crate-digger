import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from crate_digger.db import Database


class BaseRepository:
    def __init__(self, db: "Database"):
        self.db = db

    def connect(self) -> sqlite3.Connection:
        return self.db.connect()

"""Cooperative sign-in cancellation, including a guarded session commit."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from crate_digger.db import Database


class LoginCancelled(Exception):
    """The owner cancelled before the new account session was committed."""


@dataclass
class LoginControl:
    db: Database
    run_id: int

    def checkpoint(self) -> None:
        with self.db.read() as conn:
            row = conn.execute("SELECT result FROM runs WHERE id=?", (self.run_id,)).fetchone()
        if row and json.loads(row[0] or "{}").get("cancel_requested"):
            raise LoginCancelled

    @contextmanager
    def commit(self):
        # Cancellation and session persistence must agree on which happened first.
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT result FROM runs WHERE id=?", (self.run_id,)).fetchone()
            result = json.loads(row[0] or "{}") if row else {}
            if result.get("cancel_requested"):
                raise LoginCancelled
            conn.execute(
                "UPDATE runs SET result=? WHERE id=?",
                (json.dumps(result | {"login_committed": True}), self.run_id),
            )
            yield


CURRENT_LOGIN: ContextVar[LoginControl | None] = ContextVar("current_login", default=None)


def checkpoint() -> None:
    if control := CURRENT_LOGIN.get():
        control.checkpoint()


def wait(seconds: float) -> None:
    if CURRENT_LOGIN.get() is None:
        time.sleep(seconds)
        return
    deadline = time.monotonic() + seconds
    while True:
        checkpoint()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.2))


@contextmanager
def commit():
    if control := CURRENT_LOGIN.get():
        with control.commit():
            yield
    else:
        yield

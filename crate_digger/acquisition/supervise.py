"""Exec a child with Linux parent-death termination, including abrupt container shutdown."""

import ctypes
import os
import signal
import sys

if sys.platform == "linux":
    parent = int(os.environ["CRATE_DIGGER_PARENT_PID"])
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != parent:
        raise SystemExit("Acquisition parent is unavailable")
os.execvp(sys.argv[1], sys.argv[1:])  # noqa: S606 - Internal fixed executable arguments, no shell.

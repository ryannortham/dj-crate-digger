from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def lint(path: str, source: str) -> str:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--select",
            "TID251",
            "--stdin-filename",
            path,
            "-",
        ],
        input=source,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    return result.stdout


def test_vendor_libraries_are_imported_only_under_integrations() -> None:
    source = "from playwright.sync_api import sync_playwright\nimport tidalapi\n"

    shared = lint("crate_digger/ranking/example.py", source)

    assert "`playwright` is banned" in shared and "`tidalapi` is banned" in shared
    assert "banned" not in lint("crate_digger/integrations/example/plugin.py", source)

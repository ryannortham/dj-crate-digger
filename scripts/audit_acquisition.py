"""Run pip-audit on the isolated downloader with a short-lived Pillow exception."""

import subprocess
import sys
from datetime import UTC, datetime
from importlib.metadata import distributions
from pathlib import Path

SITE_PACKAGES = Path(".local/acquisition-runtime/lib/python3.12/site-packages")
EXPIRES = datetime(2026, 12, 29, 4, tzinfo=UTC)
ADVISORY = "CVE-2026-137940"


def audit_args(path: Path, now: datetime) -> list[str]:
    args = ["--path", str(path)]
    versions = [dist.version for dist in distributions(name="Pillow", path=[str(path)])]
    # Only the artwork dependency has this exception. See docs/verification.md.
    if versions == ["13.0.0"] and now < EXPIRES:
        print(
            f"::warning::Temporary acquisition audit exception for Pillow 13.0.0 "
            f"({ADVISORY}) expires {EXPIRES.isoformat()}",
            flush=True,
        )
        args.extend(["--ignore-vuln", ADVISORY])
    return args


if __name__ == "__main__":
    command = [sys.executable, "-m", "pip_audit", *audit_args(SITE_PACKAGES, datetime.now(UTC))]
    # Preserve pip-audit's exit status for all other findings and scanner errors.
    raise SystemExit(subprocess.run(command, check=False).returncode)  # noqa: S603

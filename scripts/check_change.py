"""Plan and run proportionate checks for explicitly selected repository files."""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB_PLAYWRIGHT = "playwright==1.63.0"
UV = ("uv", "run", "--frozen")

# Broad functional groups include callers whose filenames differ from the implementation.
PYTHON_GROUPS = {
    "acquisition": ("downloads",),
    "collection": ("collection*", "rekordbox", "evolving_taste", "search_plan"),
    "discovery": ("tracklists*", "search_plan", "prepared_digs", "digs"),
    "genres": ("genre*", "collection", "reads", "api", "cli"),
    "providers": ("*playback*", "*artwork*", "*links*", "*provider*", "connections"),
    "ranking": (
        "*ranking*",
        "*taste*",
        "*feedback*",
        "*assessment*",
        "*recommendation*",
        "learn",
        "outcomes",
        "identity",
    ),
    "judging": ("*decisions*", "judge*", "*assessment*", "ranking", "single_taste_engine"),
}
UI_GROUPS = {
    "collection-hosts": ("collection_hosts", "connections"),
    "security": ("owner_auth", "roundtrip", "connections"),
    "auth": ("owner_auth", "roundtrip", "connections"),
    "downloads": ("downloads",),
    "download-stream": ("downloads",),
    "genres": ("genres", "grouping"),
    "names": ("artist_names", "grouping"),
    "grouping": ("artist_names", "genres", "grouping"),
    "connections": ("connections", "control_motion", "soundcloud*", "beatport"),
    "playback": ("*playback*", "hls_cache", "soundcloud*", "beatport"),
    "media-session": ("playback",),
    "library": ("browser", "roundtrip", "review_controls", "local_feedback"),
    "people": ("people_tuning", "artist_affinities", "artist_names"),
    "artist-filters": ("people_tuning",),
    "dig": ("*dig*", "prepared_digs", "run_trace"),
    "discovery": ("*dig*", "prepared_digs", "run_trace", "control_motion"),
    "activity": ("outcomes", "run_trace"),
    "activity-filters": ("run_trace",),
    "runs": ("run_trace", "*dig*"),
    "run-trace": ("run_trace",),
    "artwork": ("*artwork*", "dig_mural"),
}


@dataclass
class Plan:
    reasons: list[str] = field(default_factory=list)
    tests: set[str] = field(default_factory=set)
    all_python: bool = False
    all_browser: bool = False
    full: bool = False
    ui: bool = False
    collection_host: bool = False


def select_tests(plan: Plan, patterns: tuple[str, ...], *, browser: bool = False) -> None:
    prefix = "test_web_" if browser else "test_"
    for pattern in patterns:
        plan.tests.update(
            str(path.relative_to(ROOT))
            for path in (ROOT / "tests").glob(f"{prefix}{pattern}.py")
            if browser or not path.name.startswith("test_web")
        )


def make_plan(files: list[str]) -> Plan:
    """Use functional groups, widening unknown and shared paths conservatively."""
    plan = Plan()
    for name in files:
        path = Path(name)
        parts = path.parts
        if name.startswith("crate_digger/interfaces/api/static/"):
            plan.ui = plan.all_browser = True
            reason = "generated web assets: all browser tests"
        elif name.startswith("collection_host/") and path.suffix != ".md":
            plan.collection_host = True
            reason = "standalone collection host: independent lint, contract and transport tests"
        elif path.suffix == ".md":
            reason = "documentation: review prose and links; no executable checks"
        elif name.startswith("tests/test_") and path.suffix == ".py":
            if (ROOT / name).is_file():
                plan.tests.add(name)
                reason = "test file: run the selected file"
            else:
                plan.all_python = True
                plan.all_browser = True
                reason = "deleted test file: verify remaining Python coverage"
        elif name.startswith("ui/src/") and ".test." in name:
            plan.ui = True
            reason = "UI test: related unit tests and UI checks"
        elif name.startswith("ui/src/"):
            plan.ui = True
            group = next(
                (key for key in UI_GROUPS if path.stem == key or path.stem.startswith(key + "-")),
                None,
            )
            if group and parts[2] in {"features", "lib"}:
                select_tests(plan, UI_GROUPS[group], browser=True)
                reason = f"UI {group}: related unit tests and browser group"
            else:
                plan.all_browser = True
                reason = "shared or unmapped UI: related unit tests and all browser tests"
        elif name.startswith("crate_digger/") and path.suffix == ".py":
            group = parts[1]
            if group in PYTHON_GROUPS:
                select_tests(plan, PYTHON_GROUPS[group])
                reason = f"Python {group}: functional test group and adapter contracts"
                select_tests(plan, ("api", "cli", "services"))
            elif group == "integrations" and len(parts) > 3:
                vendor = parts[2]
                patterns = {
                    "openai_decisions": ("*decisions*", "judge*"),
                    "tracklists_1001": ("tracklists*", "search_plan"),
                }.get(vendor, (f"{vendor}*", "genre_providers", "provider_recovery"))
                select_tests(plan, patterns)
                select_tests(plan, ("api", "cli", "services"))
                reason = f"integration {vendor}: vendor and adapter tests"
                plan.all_python |= not any(
                    (ROOT / "tests").glob(f"test_{vendor}*.py")
                ) and vendor not in {"openai_decisions", "tracklists_1001"}
            else:
                plan.all_python = plan.all_browser = True
                reason = "shared Python or adapter: all Python and browser tests"
        elif name in {
            "scripts/promote_deployment.py",
            "scripts/verify_installers.py",
            "scripts/release_timing.py",
            "scripts/ci_reliability.py",
            "scripts/ci_apt.sh",
            ".github/workflows/ci-reliability.yaml",
            "scripts/publish_image.py",
            ".github/actions/build-image/action.yaml",
            ".github/workflows/web.yaml",
            ".github/workflows/tests.yaml",
            ".github/workflows/build.yaml",
            ".github/workflows/pull-request.yaml",
            ".github/workflows/ci.yaml",
            ".github/workflows/release.yaml",
        }:
            plan.tests.update(
                {
                    "tests/test_ci_reliability.py",
                    "tests/test_ci_shard.py",
                    "tests/test_deployment.py",
                    "tests/test_release_pipeline.py",
                }
            )
            reason = "delivery pipeline: test selection, artifact integrity and deployment gates"
        elif name == "scripts/check_change.py" or name == "tests/test_check_change.py":
            plan.tests.add("tests/test_check_change.py")
            reason = "check selector: selector regression tests"
        else:
            plan.full = True
            reason = "configuration, shared test support or unknown path: full verification"
        plan.reasons.append(f"{name}: {reason}")
    return plan


def selected_formatting(files: list[str]) -> list[tuple[str, ...]]:
    formatting = []
    python = [name for name in files if name.endswith(".py") and (ROOT / name).is_file()]
    ui = [
        name.removeprefix("ui/")
        for name in files
        if name.startswith("ui/")
        and Path(name).suffix in {".ts", ".tsx", ".js", ".json", ".css", ".html"}
        and (ROOT / name).is_file()
    ]
    if python:
        formatting.append((*UV, "ruff", "format", *python))
    if ui:
        formatting.append(("npm", "--prefix", "ui", "exec", "--", "prettier", "--write", *ui))
    return formatting


def commands(plan: Plan, files: list[str], *, format_files: bool = False) -> list[tuple[str, ...]]:
    """Build commands without shell expansion; build web assets at most once."""
    if plan.full:
        return [*(selected_formatting(files) if format_files else []), ("make", "verify")]
    result: list[tuple[str, ...]] = []
    existing = [name for name in files if (ROOT / name).is_file()]
    python = [
        name
        for name in existing
        if name.endswith(".py") and not name.startswith("collection_host/")
    ]
    if python:
        result.extend(
            [
                (*UV, "ruff", "format", *(() if format_files else ("--check",)), *python),
                (*UV, "ruff", "check", *python),
            ]
        )
        production = [name for name in python if name.startswith("crate_digger/")]
        if production:
            result.extend(
                [
                    (*UV, "ruff", "check", "--preview", "--select", "PLR1702", *production),
                    (*UV, "ty", "check", "--error-on-warning"),
                ]
            )
    if plan.collection_host:
        result.append(("make", "-C", "collection_host", "check"))
    if plan.ui:
        ui_files = [
            name.removeprefix("ui/")
            for name in existing
            if name.startswith("ui/")
            and Path(name).suffix in {".ts", ".tsx", ".js", ".json", ".css", ".html"}
        ]
        if ui_files:
            result.append(
                (
                    "npm",
                    "--prefix",
                    "ui",
                    "exec",
                    "--",
                    "prettier",
                    "--write" if format_files else "--check",
                    *ui_files,
                )
            )
        typed = [name for name in ui_files if Path(name).suffix in {".ts", ".tsx"}]
        if typed:
            result.extend(
                [
                    (
                        "npm",
                        "--prefix",
                        "ui",
                        "exec",
                        "--",
                        "eslint",
                        "--max-warnings",
                        "0",
                        *typed,
                    ),
                    ("npm", "--prefix", "ui", "exec", "--", "oxlint", "--deny-warnings", *typed),
                ]
            )
        related = [
            name.removeprefix("ui/")
            for name in files
            if name.startswith("ui/src/") and Path(name).suffix in {".ts", ".tsx"}
        ]
        if related and all((ROOT / "ui" / name).is_file() for name in related):
            result.append(
                (
                    "npm",
                    "--prefix",
                    "ui",
                    "exec",
                    "--",
                    "vitest",
                    "related",
                    "--run",
                    "--passWithNoTests",
                    *related,
                )
            )
        else:
            result.append(("npm", "--prefix", "ui", "test"))
    result.extend(test_commands(plan, files))
    return result


def test_commands(plan: Plan, files: list[str]) -> list[tuple[str, ...]]:
    """Select whole suites or explicit nodes and prepare their prerequisites once."""
    result: list[tuple[str, ...]] = []
    ui_source = any(name.startswith("ui/src/") and ".test." not in name for name in files)
    build = ui_source or plan.all_browser
    if build:
        result.append(("make", "web"))
    elif plan.ui:
        result.append(("npm", "--prefix", "ui", "exec", "--", "tsc", "--noEmit"))
    selected = sorted(plan.tests)
    if plan.all_python or plan.all_browser:
        selected = []
        if plan.all_python != plan.all_browser:
            selected.extend(("--suite", "browser" if plan.all_browser else "backend"))
            for name in sorted(plan.tests):
                selected.extend(("--also", name))
        if plan.all_browser:
            result.append(("make", "browser-audio"))
    if plan.tests or plan.all_python or plan.all_browser:
        if not (plan.all_python or plan.all_browser) and any(
            name.startswith("tests/test_") and name.endswith(".py") for name in files
        ):
            result.append(
                (
                    *UV,
                    "--with",
                    WEB_PLAYWRIGHT,
                    "python",
                    "-m",
                    "pytest",
                    "-q",
                    "--collect-only",
                    "-p",
                    "scripts.ci_shard",
                    "--suite",
                    "browser",
                )
            )
        if not build:
            # Resolve indirect browser fixtures before preparing a selected test file.
            selected.insert(0, "--prepare-browser")
        elif not plan.all_browser:
            result.append(("make", "browser-audio"))
        result.append(
            (
                *UV,
                "--with",
                WEB_PLAYWRIGHT,
                "python",
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "-p",
                "scripts.ci_shard",
                *selected,
            )
        )
    return result


def changed_files() -> list[str]:
    """Include staged, unstaged, deleted and untracked paths, including rename origins."""
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("Git is required to inspect changed files")
    tracked = subprocess.check_output(  # noqa: S603 -- fixed Git arguments, no shell
        [git, "diff", "--name-only", "--no-renames", "-z", "HEAD"], cwd=ROOT
    )
    untracked = subprocess.check_output(  # noqa: S603 -- fixed Git arguments, no shell
        [git, "ls-files", "--others", "--exclude-standard", "-z"], cwd=ROOT
    )
    return sorted(set(os.fsdecode(name) for name in (tracked + untracked).split(b"\0") if name))


def describe(command: tuple[str, ...]) -> str:
    if command[0] == "npm":
        return f"(in ui/) {shlex.join(('npm', *command[3:]))}"
    return shlex.join(command)


def run_checks(checks: list[tuple[str, ...]]) -> int:
    """Keep complete output on disk and show bounded diagnostics on failure."""
    directory = ROOT / ".local/checks"
    directory.mkdir(parents=True, exist_ok=True)
    env = os.environ | {"CRATE_DIGGER_REQUIRE_BROWSERS": "1"}
    for index, command in enumerate(checks, 1):
        with tempfile.NamedTemporaryFile(
            mode="w", prefix="check-", suffix=".log", dir=directory, delete=False
        ) as log:
            print(f"[{index}/{len(checks)}] {describe(command)}\nLog: {log.name}", flush=True)
            # npm exec's prefix locates tools but does not change their working directory.
            cwd = ROOT / "ui" if command[0] == "npm" else ROOT
            actual = ("npm", *command[3:]) if command[0] == "npm" else command
            try:
                completed = subprocess.run(  # noqa: S603 -- argument arrays, no shell
                    actual, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, check=False
                )
            except OSError as error:
                print(f"Could not start check: {error}")
                return 1
        if completed.returncode:
            print("\n".join(Path(log.name).read_text(errors="replace").splitlines()[-60:]))
            print(f"FAILED ({completed.returncode}); full log: {log.name}")
            return 1
        summary = next(
            (
                line
                for line in reversed(Path(log.name).read_text(errors="replace").splitlines())
                if " passed" in line or "No test files found" in line
            ),
            "",
        )
        print(f"PASS {summary}".rstrip(), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="repository-relative files belonging to this task")
    parser.add_argument("--changed", action="store_true", help="include ALL current Git changes")
    parser.add_argument("--plan", action="store_true", help="print checks without running them")
    parser.add_argument(
        "--format", action="store_true", help="format selected existing files before checking"
    )
    parser.add_argument(
        "--test", action="append", default=[], help="additional pytest file or node ID"
    )
    args = parser.parse_args()
    files = sorted(set(args.files + (changed_files() if args.changed else [])))
    if not files:
        parser.error("supply task files, or --changed to include all current edits")
    for name in files:
        if Path(name).is_absolute() or ".." in Path(name).parts:
            parser.error(f"use repository-relative paths: {name}")
        if not (ROOT / name).is_file() and name not in changed_files():
            parser.error(f"unknown file: {name}")
    plan = make_plan(files)
    plan.tests.update(args.test)
    for reason in plan.reasons:
        print(reason)
    checks = commands(plan, files, format_files=args.format)
    for command in checks:
        print(f"  {describe(command)}")
    print(
        "Scope uses maintained groups; add --test for affected callers beyond these groups.",
        flush=True,
    )
    return 0 if args.plan else run_checks(checks)


if __name__ == "__main__":
    raise SystemExit(main())

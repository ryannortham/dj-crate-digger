"""Classify collected pytest cases before distributing either suite over CI workers."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

BROWSER_LIMIT = 149


def pytest_addoption(parser):
    parser.addoption("--suite", choices=("browser", "backend"))
    parser.addoption("--also", action="append", default=[], help="Include this file or node too")
    parser.addoption("--inventory", type=Path)
    parser.addoption("--prepare-browser", action="store_true")


def uses_browser(item):
    # engine_page selects its browser dynamically, outside pytest's static fixture closure.
    return bool({"web_playwright", "engine_page"}.intersection(item.fixturenames)) or bool(
        item.get_closest_marker("browser")
    )


def browser_shard(items, index, count, estimates=None):
    """Place the longest cases first, then restore collection order within each worker."""
    if estimates is None:
        estimates = json.loads(Path(__file__).with_name("browser_times.json").read_text())
    loads = [0] * count
    chosen = set()
    for item in sorted(items, key=lambda case: estimates.get(case.nodeid, 7), reverse=True):
        worker = min(range(count), key=loads.__getitem__)
        loads[worker] += estimates.get(item.nodeid, 7)
        if worker == index:
            chosen.add(item.nodeid)
    return [item for item in items if item.nodeid in chosen]


def includes(node, selector):
    return node == selector or node.startswith((selector + "::", selector + "["))


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    suite = config.getoption("suite")
    extras = config.getoption("also")
    inventory = {item.nodeid: "browser" if uses_browser(item) else "backend" for item in items}
    browser_count = sum(suite_name == "browser" for suite_name in inventory.values())
    if browser_count > BROWSER_LIMIT:
        raise pytest.UsageError(
            f"Collected {browser_count} browser cases before sharding, limit {BROWSER_LIMIT}. "
            "Move duplicated behaviour into component or API tests."
        )
    if len(inventory) != len(items):
        raise pytest.UsageError("Duplicate pytest node IDs")
    selected = [item for item in items if not suite or inventory[item.nodeid] == suite]
    for selector in extras:
        matches = [item for item in items if includes(item.nodeid, selector)]
        if not matches:
            raise pytest.UsageError(f"No tests matched {selector}")
        selected.extend(item for item in matches if item not in selected)

    index = int(os.environ.get("SHARD_INDEX", "0"))
    count = int(os.environ.get("SHARD_COUNT", "1"))
    if not 0 <= index < count:
        raise pytest.UsageError("Expected 0 <= SHARD_INDEX < SHARD_COUNT")
    if suite == "browser" and count > 1:
        selected = browser_shard(selected, index, count)
    else:
        selected = selected[index::count]
    keep = set(selected)
    config.hook.pytest_deselected(items=[item for item in items if item not in keep])
    items[:] = selected
    if path := config.getoption("inventory"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"cases": inventory, "selected": [i.nodeid for i in items]}))
    if config.getoption("prepare_browser") and not config.option.collectonly:
        targets = []
        if any(uses_browser(item) for item in items):
            targets.append("web")
        if targets or any("audio_helpers" in vars(item.module) for item in items):
            targets.append("browser-audio")
        if targets:
            make = shutil.which("make")
            if not make:
                raise pytest.UsageError("Browser checks require make")
            subprocess.run([make, *targets], cwd=config.rootpath, check=True)  # noqa: S603 - fixed targets

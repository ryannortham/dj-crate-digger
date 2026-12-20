"""Classify collected pytest cases before distributing either suite over CI workers."""

import json
import os
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

BROWSER_LIMIT = 114
MAX_BROWSER_PARAMS = 2
# Exceptions need an exact unparametrised node ID and a browser-specific reason.
BROWSER_PARAM_ALLOWLIST: frozenset[str] = frozenset()
BROWSER_GUIDANCE = (
    "Move UI state, error/retry, filtering and escaping checks to Vitest "
    "(ui/src/**/*.test.{ts,tsx}) or backend pytest. Switch viewports, themes and "
    "reduced_motion inside one Playwright session (set_viewport_size / emulate_media) "
    "instead of @pytest.mark.parametrize. Do not raise BROWSER_LIMIT without owner approval."
)


# Assign only after fixture classification. Mixed modules can contribute to both suites.
# New backend modules run with the application, new browser modules with the workspace.
DISCOVERY = {
    "artist_taste",
    "assessment_refresh",
    "decisions",
    "decisions_spend",
    "digs",
    "evolving_taste",
    "genres",
    "judge_choice",
    "learn",
    "local_feedback",
    "person_recommendations",
    "prepared_digs",
    "ranking",
    "recommendation_readiness",
    "search_plan",
    "search_target_terminology",
    "taste_settings",
    "tracklists",
    "tracklists_1001",
}
API_ACCESS = {
    "api",
    "artwork",
    "collection_hosts",
    "connections",
    "name_validation",
    "outcomes",
    "owner_auth",
    "reads",
    "run_progress",
}
BROWSER_AREAS = {
    "Artist profiles": "artist_affinities portrait_crops",
    "Artist navigation": "people_tuning",
    "Library metadata": "artist_names genres",
    "Dig preparation": "prepared_digs dig_mural dig_completion",
    "Downloads": "downloads run_trace",
    "Playback": "playback hls_cache",
    "Music providers and queue": "beatport soundcloud soundcloud_login soundcloud_search play_queue",
    "Track reviews": (
        "review_controls local_feedback outcomes track_filters grouping display_trust"
    ),
    "Library browsing": "browser roundtrip",
    "Layout and motion": (
        "loading visual_preview motion control_motion track_transitions "
        "hover_controls control_semantics"
    ),
    "Workspace": "artwork artwork_loading empty_states",
    "Source connections": "connections tracklists_1001 collection_hosts owner_auth",
}
AREA_BY_MODULE = {
    module: area for area, modules in BROWSER_AREAS.items() for module in modules.split()
}


def case_area(nodeid, suite):
    path, _, case = nodeid.partition("::")
    module = Path(path).stem.removeprefix("test_")
    if suite == "backend":
        if module in API_ACCESS:
            return "API and access"
        return "Discovery and ranking" if module in DISCOVERY else "Application services"
    module = module.removeprefix("web_")
    if module == "people_tuning" and case.startswith("test_artist"):
        return "Artist profiles"
    return AREA_BY_MODULE.get(module, "Workspace")


def pytest_addoption(parser):
    parser.addoption("--suite", choices=("browser", "backend"))
    parser.addoption("--test-area", help="Run one functional area of the selected suite")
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


def select_worker(selected, suite, area, extras):
    index = int(os.environ.get("SHARD_INDEX", "0"))
    count = int(os.environ.get("SHARD_COUNT", "1"))
    if not 0 <= index < count:
        raise pytest.UsageError("Expected 0 <= SHARD_INDEX < SHARD_COUNT")
    if area:
        if not suite or count != 1 or extras:
            raise pytest.UsageError(
                "--test-area requires one suite without extra selectors or shards"
            )
        selected = [item for item in selected if case_area(item.nodeid, suite) == area]
        if not selected:
            raise pytest.UsageError(f"No {suite} cases for --test-area={area}")
        return selected
    if suite == "browser" and count > 1:
        return browser_shard(selected, index, count)
    return selected[index::count]


def check_browser_budget(inventory):
    """Check the whole collection before selecting suites, areas or workers."""
    counts = Counter(
        node.partition("[")[0] for node, suite in inventory.items() if suite == "browser"
    )
    problems = []
    if counts.total() > BROWSER_LIMIT:
        problems.append(
            f"Collected {counts.total()} browser cases before sharding, limit {BROWSER_LIMIT}."
        )
    for node, count in counts.items():
        if count > MAX_BROWSER_PARAMS and node not in BROWSER_PARAM_ALLOWLIST:
            problems.append(f"{node} ({count}) exceeds {MAX_BROWSER_PARAMS} parametrised cases.")
    if problems:
        raise pytest.UsageError("\n".join([*problems, BROWSER_GUIDANCE]))


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    suite = config.getoption("suite")
    extras = config.getoption("also")
    inventory = {item.nodeid: "browser" if uses_browser(item) else "backend" for item in items}
    if len(inventory) != len(items):
        raise pytest.UsageError("Duplicate pytest node IDs")
    check_browser_budget(inventory)
    selected = [item for item in items if not suite or inventory[item.nodeid] == suite]
    for selector in extras:
        matches = [item for item in items if includes(item.nodeid, selector)]
        if not matches:
            raise pytest.UsageError(f"No tests matched {selector}")
        selected.extend(item for item in matches if item not in selected)

    selected = select_worker(selected, suite, config.getoption("test_area"), extras)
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

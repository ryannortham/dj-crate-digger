"""The matrix must partition the actual collected fixtures, including indirect launches."""

from types import SimpleNamespace

import pytest

from scripts import ci_shard
from scripts.ci_shard import includes, pytest_collection_modifyitems, uses_browser


class Case:
    def __init__(self, nodeid, *fixtures, marked=False):
        self.nodeid = nodeid
        self.fixturenames = fixtures
        self.marked = marked

    def get_closest_marker(self, name):
        return name == "browser" and self.marked


def test_matrix_splits_after_classification_without_duplicates(monkeypatch):
    cases = [
        Case("tests/test_web_serving.py::test_assets"),
        Case("tests/test_source.py::test_submit", "browser_page", "web_playwright"),
        Case("tests/test_controls.py::test_audio[firefox]", "engine_page"),
        Case("tests/test_controls.py::test_audio[chromium]", "engine_page"),
        Case("tests/test_source.py::test_parse"),
        Case("tests/test_direct.py::test_direct", marked=True),
    ]
    selected = []
    for suite, count in (("browser", 3), ("backend", 2)):
        for index in range(count):
            monkeypatch.setenv("SHARD_INDEX", str(index))
            monkeypatch.setenv("SHARD_COUNT", str(count))
            options = {"suite": suite, "also": []}
            config = SimpleNamespace(
                getoption=options.get,
                hook=SimpleNamespace(pytest_deselected=lambda items: None),
            )
            items = cases.copy()
            pytest_collection_modifyitems(config, items)
            assert items and all(uses_browser(item) == (suite == "browser") for item in items)
            selected.extend(items)
    assert sorted(i.nodeid for i in selected) == sorted(i.nodeid for i in cases)
    assert not uses_browser(cases[0])
    assert all(map(uses_browser, [*cases[1:4], cases[-1]]))
    monkeypatch.setenv("SHARD_INDEX", "2")
    with pytest.raises(pytest.UsageError, match="SHARD_INDEX"):
        pytest_collection_modifyitems(config, cases)


def test_focused_extra_matches_only_complete_selector():
    node = "tests/test_example.py::test_play[firefox]"
    assert includes(node, node)
    assert includes(node, "tests/test_example.py")
    assert includes(node, "tests/test_example.py::test_play")
    assert not includes(node, "tests/test_example.py::test_pla")


def assert_budget_guidance(message):
    assert "Vitest" in message and "ui/src/**/*.test.{ts,tsx}" in message
    assert "backend pytest" in message
    assert "set_viewport_size" in message and "emulate_media" in message
    assert "@pytest.mark.parametrize" in message
    assert "Do not raise BROWSER_LIMIT without owner approval" in message


def test_browser_ceiling_counts_parameters_before_sharding(monkeypatch):
    monkeypatch.setenv("SHARD_COUNT", "12")
    monkeypatch.setenv("SHARD_INDEX", "0")
    config = SimpleNamespace(
        getoption={"suite": "browser", "also": []}.get,
        hook=SimpleNamespace(pytest_deselected=lambda items: None),
    )
    # Keep the approved upper bound independent of the plugin's setting.
    limit = ci_shard.BROWSER_LIMIT
    assert limit <= 114, "Do not raise BROWSER_LIMIT without owner approval"
    cases = [Case(f"test_ui.py::test_view_{i // 2}[{i % 2}]", "engine_page") for i in range(limit)]
    pytest_collection_modifyitems(config, cases.copy())
    with pytest.raises(pytest.UsageError) as exc_info:
        pytest_collection_modifyitems(config, [*cases, Case("test_direct", marked=True)])
    message = str(exc_info.value)
    assert f"{limit + 1} browser cases before sharding, limit {limit}" in message
    assert_budget_guidance(message)


def test_browser_parametrization_limit_rejects_excess_cases_unless_allowlisted(monkeypatch):
    monkeypatch.delenv("SHARD_INDEX", raising=False)
    monkeypatch.delenv("SHARD_COUNT", raising=False)
    config = SimpleNamespace(
        getoption={"suite": "browser", "also": []}.get,
        hook=SimpleNamespace(pytest_deselected=lambda items: None),
    )
    two_cases = [
        Case("test_ui.py::test_layout[desktop]", "web_playwright"),
        Case("test_ui.py::test_layout[phone]", "web_playwright"),
    ]
    backend_cases = [Case(f"test_api.py::test_contract[{i}]") for i in range(4)]
    pytest_collection_modifyitems(config, [*two_cases, *backend_cases])

    three_cases = [*two_cases, Case("test_ui.py::test_layout[tablet]", "web_playwright")]
    with pytest.raises(pytest.UsageError) as exc_info:
        pytest_collection_modifyitems(config, three_cases.copy())
    message = str(exc_info.value)
    assert "test_ui.py::test_layout (3)" in message
    assert_budget_guidance(message)

    monkeypatch.setattr(ci_shard, "BROWSER_PARAM_ALLOWLIST", {"test_ui.py::test_layout"})
    items = three_cases.copy()
    pytest_collection_modifyitems(config, items)
    assert len(items) == 3


def test_report_checks_inventory_and_junit_before_aggregating(tmp_path, capsys):
    import json

    from scripts.browser_report import report

    cases = {"tests/test_a.py::Pack::test_x[::1]": "backend", "tests/test_b.py::test_y": "browser"}
    for index, (node, module, name) in enumerate(
        zip(cases, ["tests.test_a.Pack", "tests.test_b"], ["test_x[::1]", "test_y"], strict=True)
    ):
        folder = tmp_path / str(index)
        folder.mkdir()
        (folder / "inventory.json").write_text(json.dumps({"cases": cases, "selected": [node]}))
        xml = folder / "pytest.xml"
        xml.write_text(
            '<testsuites><testsuite time="3" timestamp="2026-12-12T00:00:00+00:00">'
            f'<testcase classname="{module}" name="{name}" time="2"/></testsuite></testsuites>'
        )
    report(tmp_path)
    output = capsys.readouterr().out
    assert "2 cases including 1 browser" in output
    assert "case time 2.0s" in output and "elapsed 3.0s" in output
    assert "test_y" in output and "test_x" not in output
    xml.write_text(xml.read_text().replace("test_y", "test_other"))
    with pytest.raises(ValueError, match="JUnit differs"):
        report(tmp_path)


def test_long_browser_cases_are_distributed_before_unmeasured_ones():
    cases = [Case(name) for name in ("short", "long", "other", "longest", "new")]
    estimates = {"longest": 30, "long": 20}
    assert ci_shard.browser_shard(cases, 0, 2, estimates) == [cases[3], cases[4]]
    assert ci_shard.browser_shard(cases, 1, 2, estimates) == [cases[0], cases[1], cases[2]]


def test_feature_matrices_select_each_case_once(monkeypatch):
    from pathlib import Path

    import yaml

    from scripts.ci_shard import BROWSER_AREAS

    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/tests.yaml"
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    monkeypatch.delenv("SHARD_INDEX", raising=False)
    monkeypatch.delenv("SHARD_COUNT", raising=False)
    cases = [
        Case("tests/test_ranking.py::test_fit"),
        Case("tests/test_api.py::test_status"),
        Case("tests/test_new.py::test_backend"),
        Case("tests/test_new.py::test_view", "engine_page"),
        Case("tests/test_web_people_tuning.py::test_artist_cards", "web_playwright"),
        Case("tests/test_web_people_tuning.py::test_profile", "web_playwright"),
    ]
    for modules in BROWSER_AREAS.values():
        cases.extend(
            Case(f"tests/test_web_{name}.py::test_ui", marked=True) for name in modules.split()
        )
    selected = []
    for suite in ("backend", "browser"):
        job = jobs[f"{suite}-tests"]
        assert job["env"]["TEST_SUITE"] == suite
        for area in job["strategy"]["matrix"]["area"]:
            options = {"suite": suite, "also": [], "test_area": area}
            config = SimpleNamespace(
                getoption=options.get,
                hook=SimpleNamespace(pytest_deselected=lambda items: None),
            )
            items = cases.copy()
            pytest_collection_modifyitems(config, items)
            assert items and all(uses_browser(item) == (suite == "browser") for item in items)
            selected.extend(items)
    assert sorted(i.nodeid for i in selected) == sorted(i.nodeid for i in cases)
    options["test_area"] = "Missing"
    with pytest.raises(pytest.UsageError, match="No browser cases"):
        pytest_collection_modifyitems(config, cases.copy())


def test_release_requires_complete_checks_and_the_smoke_tested_image():
    from pathlib import Path

    import yaml

    workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
    ci = yaml.safe_load((workflows / "ci.yaml").read_text())["jobs"]
    release = yaml.safe_load((workflows / "release.yaml").read_text())["jobs"]
    pr = yaml.safe_load((workflows / "pull-request.yaml").read_text())["jobs"]
    tests = yaml.safe_load((workflows / "tests.yaml").read_text())["jobs"]
    assert set(tests["checks"]["needs"]) == {
        "verify",
        "security",
        "ui",
        "collection-host",
        "backend-tests",
        "browser-tests",
    }
    for workflow in (pr, ci):
        assert workflow["tests"]["needs"] == "web"
        assert "mac" not in workflow
        assert workflow["image"]["needs"] == "web"
        assert workflow["image"]["permissions"] == {"contents": "read", "packages": "read"}
    assert "publish" not in pr
    assert set(ci["publish"]["needs"]) == {"tests", "image"}
    assert "github.event_name != 'pull_request'" in ci["publish"]["if"]
    assert ci["publish"]["permissions"] == {"contents": "read", "packages": "write"}
    assert ci["deployment"]["needs"] == "publish"
    assert release["mac"]["uses"] == "./.github/workflows/build.yaml"
    assert release["mac"]["if"] == "startsWith(github.ref, 'refs/tags/v')"
    assert release["ci"]["needs"] == "mac"
    assert release["ci"]["uses"] == "./.github/workflows/ci.yaml"
    assert release["ci"]["with"]["version_release"] is True
    assert release["release"]["needs"] == "ci"
    assert "release" not in ci

    action = yaml.safe_load((workflows.parent / "actions/build-image/action.yaml").read_text())
    assert action["inputs"]["include-installer"]["default"] == "false"
    steps = action["runs"]["steps"]
    for step in steps:
        if "Mac installer" in step["name"]:
            assert step["if"] == "inputs.include-installer == 'true'"
    load = next(i for i, step in enumerate(steps) if step.get("id") == "loaded")
    smoke = next(i for i, step in enumerate(steps) if "smoke_container.py" in step.get("run", ""))
    assert load < smoke
    assert action["outputs"]["digest"]["value"] == "${{ steps.loaded.outputs.digest }}"
    build, prepare, upload = ci["image"]["steps"][-3:]
    assert pr["image"]["steps"][-1]["uses"] == build["uses"] == "./.github/actions/build-image"
    assert "inputs.version_release" in build["with"]["include-installer"]
    assert "--prepare" in prepare["run"] and upload["id"] == "upload"
    assert ci["image"]["outputs"]["digest"] == "${{ steps.image.outputs.digest }}"
    publication = ci["publish"]["steps"]
    push = next(step for step in publication if step.get("id") == "publish")
    assert push["env"]["TESTED_DIGEST"] == "${{ needs.image.outputs.digest }}"


def test_mac_runtime_cache_never_skips_installer_validation():
    from pathlib import Path

    import yaml

    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/build.yaml"
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    assert set(jobs) == {"mac"}
    assert all("needs" not in job for job in jobs.values())
    assert jobs["mac"]["runs-on"] == "macos-15"
    assert "strategy" not in jobs["mac"]
    steps = jobs["mac"]["steps"]
    cache = next(step for step in steps if step.get("id") == "runtime")
    assert cache["with"]["path"] == "collection_host/dist/collection-host"
    for part in ("macos-15", "arm64", "env.UV_PYTHON", "steps.source.outputs.tree"):
        assert part in cache["with"]["key"]
    commands = "\n".join(step.get("run", "") for step in steps if "if" not in step)
    assert "HEAD:collection_host" in commands
    assert "targets=(check)" in commands
    assert 'if [[ "$CACHE_HIT" != true ]]; then targets+=(bundle); fi' in commands
    assert "native/release.py --prebuilt" in commands
    assert "shasum -a 256 -c" in commands

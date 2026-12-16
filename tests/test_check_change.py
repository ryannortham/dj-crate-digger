"""Verification selection must widen uncertain changes and retain explicit coverage."""

import sys
from pathlib import Path
from runpy import run_path

CHECK = run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_change.py"))


def test_genres_selects_functional_tests_and_contracts_without_browsers():
    plan = CHECK["make_plan"](["crate_digger/genres/parsing.py"])
    assert {
        "tests/test_genre_parsing.py",
        "tests/test_api.py",
        "tests/test_services.py",
    } <= plan.tests
    assert not plan.all_browser
    assert not plan.all_python
    assert not plan.full


def test_shared_database_selects_all_python_and_browser_tests():
    plan = CHECK["make_plan"](["crate_digger/db/migrations.py"])
    assert plan.all_python and plan.all_browser
    commands = CHECK["commands"](plan, [])
    pytest = commands[-1]
    assert "scripts.ci_shard" in pytest
    assert "--suite" not in pytest  # unfiltered collection includes both suites
    assert commands.count(("make", "web")) == 1


def test_ui_feature_checks_related_units_and_browser_contract():
    files = ["ui/src/features/genres.tsx"]
    plan = CHECK["make_plan"](files)
    commands = CHECK["commands"](plan, files)
    assert "tests/test_web_genres.py" in plan.tests
    assert not plan.all_browser
    assert any(
        "related" in command and "src/features/genres.tsx" in command for command in commands
    )
    assert commands.count(("make", "web")) == 1


def test_shared_motion_and_css_widen_browser_coverage():
    for name in ["ui/src/styles.css", "ui/src/hooks/use-panel-motion.ts"]:
        assert CHECK["make_plan"]([name]).all_browser


def test_unknown_code_and_shared_helpers_fail_closed():
    for name in ["new_module.py", "tests/conftest.py", "tests/web_helpers.py", "uv.lock"]:
        plan = CHECK["make_plan"]([name])
        assert plan.full
        assert CHECK["commands"](plan, [name]) == [("make", "verify")]


def test_documentation_does_not_run_application_checks():
    files = ["AGENTS.md", "docs/verification.md"]
    assert CHECK["commands"](CHECK["make_plan"](files), files) == []


def test_selected_test_and_extra_node_are_preserved():
    files = ["tests/test_check_change.py"]
    plan = CHECK["make_plan"](files)
    plan.tests.add("tests/test_api.py::test_auth")
    commands = CHECK["commands"](plan, files)
    assert "tests/test_api.py::test_auth" in commands[-1]
    assert "tests/test_check_change.py" in commands[-1]


def test_browser_test_edits_check_ci_browser_limit_before_running():
    for path in ("tests/test_web_motion.py", "tests/test_tracklists_1001.py"):
        files = [path]
        commands = CHECK["commands"](CHECK["make_plan"](files), files)
        collect_index = next(
            index
            for index, command in enumerate(commands)
            if "--collect-only" in command and "--suite" in command and "browser" in command
        )
        assert collect_index < len(commands) - 1
        assert path in commands[-1]


def test_discovery_and_connections_features_include_control_motion():
    for path in ("ui/src/features/discovery.tsx", "ui/src/features/connections.tsx"):
        assert "tests/test_web_control_motion.py" in CHECK["make_plan"]([path]).tests


def test_selector_checks_itself_without_full_suite():
    files = ["scripts/check_change.py"]
    plan = CHECK["make_plan"](files)
    assert plan.tests == {"tests/test_check_change.py"}
    assert not plan.full


def test_ui_test_only_checks_do_not_rebuild_assets():
    files = ["ui/src/lib/api.test.ts"]
    commands = CHECK["commands"](CHECK["make_plan"](files), files)
    assert ("make", "web") not in commands
    assert any("tsc" in command for command in commands)


def test_deleted_ui_source_falls_back_to_all_units():
    files = ["ui/src/lib/deleted-module.ts"]
    commands = CHECK["commands"](CHECK["make_plan"](files), files)
    assert ("npm", "--prefix", "ui", "test") in commands
    assert not any("related" in command for command in commands)


def test_deleted_test_does_not_pass_a_missing_file_to_pytest():
    files = ["tests/test_deleted_module.py"]
    plan = CHECK["make_plan"](files)
    assert plan.all_python
    assert files[0] not in CHECK["commands"](plan, files)[-1]


def test_failed_check_keeps_full_log_limits_output_and_stops(tmp_path, monkeypatch, capsys):
    runner = CHECK["run_checks"]
    monkeypatch.setitem(runner.__globals__, "ROOT", tmp_path)
    marker = tmp_path / "should-not-run"
    checks = [
        (sys.executable, "-c", "print('detail\\n' * 200); raise SystemExit(3)"),
        (sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"),
    ]
    assert runner(checks) == 1
    assert not marker.exists()
    output = capsys.readouterr().out
    assert len(output.splitlines()) < 70
    assert "FAILED (3)" in output
    logs = list((tmp_path / ".local/checks").glob("*.log"))
    assert len(logs) == 1
    assert logs[0].read_text().count("detail") == 200


def test_successful_check_reports_counts_without_dumping_log(tmp_path, monkeypatch, capsys):
    runner = CHECK["run_checks"]
    monkeypatch.setitem(runner.__globals__, "ROOT", tmp_path)
    assert runner([(sys.executable, "-c", "print('verbose detail'); print('9 passed in 1s')")]) == 0
    output = capsys.readouterr().out
    assert "PASS 9 passed in 1s" in output
    assert "\nverbose detail\n" not in output


def test_full_fallback_still_formats_only_selected_files():
    files = ["Makefile", "scripts/check_change.py"]
    commands = CHECK["commands"](CHECK["make_plan"](files), files, format_files=True)
    assert commands[0] == (*CHECK["UV"], "ruff", "format", "scripts/check_change.py")
    assert commands[-1] == ("make", "verify")


def test_standalone_collection_host_uses_its_own_checks():
    files = [
        "collection_host/src/collection_host/service.py",
        "collection_host/native/install-windows.ps1",
    ]
    plan = CHECK["make_plan"](files)
    assert not plan.full
    assert CHECK["commands"](plan, files) == [("make", "-C", "collection_host", "check")]


def test_authentication_checks_include_browser_and_adapter_contracts():
    plan = CHECK["make_plan"](["crate_digger/app/auth.py"])
    assert plan.all_browser and plan.all_python
    ui = CHECK["make_plan"](["ui/src/features/security.tsx"])
    assert "tests/test_web_owner_auth.py" in ui.tests
    assert "tests/test_web_roundtrip.py" in ui.tests


def test_delivery_checks_include_native_artifact_validation():
    for path in (
        ".github/actions/build-image/action.yaml",
        ".github/workflows/web.yaml",
        ".github/workflows/tests.yaml",
        ".github/workflows/ci-reliability.yaml",
        "scripts/ci_reliability.py",
        "scripts/ci_apt.sh",
        ".github/workflows/build.yaml",
        ".github/workflows/pull-request.yaml",
        ".github/workflows/ci.yaml",
        ".github/workflows/release.yaml",
        "scripts/verify_installers.py",
    ):
        plan = CHECK["make_plan"]([path])
        assert {
            "tests/test_ci_reliability.py",
            "tests/test_ci_shard.py",
            "tests/test_deployment.py",
            "tests/test_release_pipeline.py",
        } <= plan.tests
        assert not plan.full

from __future__ import annotations

import json

import typer
from typer.testing import CliRunner

from crate_digger.app.progress import describe
from crate_digger.interfaces.cli.commands import app

runner = CliRunner()


def test_search_target_settings_use_current_names_without_aliases() -> None:
    changed = runner.invoke(
        app, ["settings", "set", "search_target_exploration_share", "0.37", "--json"]
    )
    assert changed.exit_code == 0, changed.output
    listed = runner.invoke(app, ["settings", "list", "--json"])
    assert json.loads(listed.stdout)["search_target_exploration_share"] == 0.37
    rejected = runner.invoke(app, ["settings", "set", "anchor_exploration_share", "0.4", "--json"])
    assert rejected.exit_code == 1 and "unknown setting" in rejected.stderr


def leaf_commands(command, path: tuple[str, ...] = ()) -> list:
    if hasattr(command, "commands"):
        return [
            leaf
            for name, sub in command.commands.items()
            for leaf in leaf_commands(sub, (*path, name))
        ]
    return [(" ".join(path), command)]


def test_every_command_has_help_and_json() -> None:
    commands = leaf_commands(typer.main.get_command(app))

    assert len(commands) == 38
    for path, command in commands:
        for part in ("**Reads**", "**Writes**", "**Prints**"):
            assert part in (command.help or ""), f"{path} help lacks {part}"
        if path != "serve":
            assert "--json" in {opt for p in command.params for opt in p.opts}, path


def test_commands_print_summaries_json_and_exit_codes() -> None:
    added = runner.invoke(
        app, ["tracklists", "add", "--file", "-", "--title", "Me @ Home"], "A - B\n"
    )
    listed = runner.invoke(app, ["tracklists", "list", "--json"])
    plan = runner.invoke(app, ["tracklists", "fetch", "--dry-run", "--json"])
    missing = runner.invoke(app, ["tracks", "show", "999"])
    status = runner.invoke(app, ["status"])

    assert added.exit_code == 0 and "Run #1 tracklists-add: done" in added.stdout
    assert "Stored tracklist #1: Me @ Home (1 tracks, 0 owned)" in added.stdout
    assert json.loads(listed.stdout)[0]["title"] == "Me @ Home"
    assert json.loads(plan.stdout)["dry_run"] is True
    assert missing.exit_code == 1 and "No track 999" in missing.stderr
    assert status.exit_code == 0 and "Next steps:" in status.stdout


def test_progress_lines_read_as_sentences() -> None:
    assert describe("search_results", {"artist": "Odd Mob", "found": 30}) == (
        "Odd Mob: 30 tracklists found"
    )
    assert describe("set_skipped", {"reason": "old", "url": "https://x", "stats": object()}) == (
        "  skipped, old: https://x"
    )


def test_unknown_progress_events_fall_back_to_raw_fields() -> None:
    assert describe("new_event", {"count": 3, "stats": object()}) == "new_event count=3"


def test_judge_errors_show_even_when_no_request_succeeded() -> None:
    from crate_digger.interfaces.cli import display

    spend = {"requests": 0, "input_tokens": 0, "usd": 0.0, "errors": 3, "first_error": "401"}
    data = {"items": [], "candidates": 0, "excluded": 0, "model_version": 0, "judge": True}

    text = display.queue_list(data | {"notes": [], "spend": spend})

    assert "3 errors (first: 401)" in text


def test_crates_and_history_cli_json_and_summaries() -> None:
    added = runner.invoke(
        app, ["tracklists", "add", "--file", "-", "--title", "DJ @ Home"], "A - B\n"
    )
    assert added.exit_code == 0
    made = runner.invoke(
        app, ["crates", "create", "--selector", "DJ", "--name", "Home finds", "--json"]
    )
    assert made.exit_code == 0, made.output
    crate = json.loads(made.stdout)["result"]
    assert crate["url"] == f"http://localhost:8000/crates/{crate['id']}"
    listed = runner.invoke(app, ["crates", "list", "--json"])
    assert json.loads(listed.stdout)["total"] == 1
    shown = runner.invoke(app, ["crates", "show", str(crate["id"])])
    assert shown.exit_code == 0 and "Home finds" in shown.stdout and crate["url"] in shown.stdout
    reviewed = runner.invoke(
        app,
        [
            "tracks",
            "review",
            str(crate["items"][0]["track_id"]),
            "up",
            "--crate-id",
            str(crate["id"]),
            "--json",
        ],
    )
    assert reviewed.exit_code == 0, reviewed.output
    history = runner.invoke(app, ["tracks", "history", "--verdict", "up", "--json"])
    assert json.loads(history.stdout)["items"][0]["crate_id"] == crate["id"]
    removed = runner.invoke(app, ["queue", "list", "--intent", "deeper"])
    assert removed.exit_code == 2

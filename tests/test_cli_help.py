from typer.testing import CliRunner

from crate_digger.cli import app

runner = CliRunner()


def _normalise(text: str) -> str:
    return " ".join(text.split())


def test_root_help_lists_meaningful_command_summaries() -> None:
    result = runner.invoke(app, ["--help"])
    output = _normalise(result.output)

    assert result.exit_code == 0
    assert "Local rekordbox-assisted crate digging workflow" in output
    assert "Create or migrate the local SQLite database" in output
    assert "Run the guided end-to-end workflow" in output
    assert "Look up Tidal matches for the current investigation" in output


def test_dig_help_explains_workflow_and_examples() -> None:
    result = runner.invoke(app, ["dig", "--help"])
    output = _normalise(result.output)

    assert result.exit_code == 0
    assert "Run the guided end-to-end workflow" in output
    assert "--skip-extract" in output
    assert "leave pending candidates unevaluated" in output
    assert "crate-digger dig --skip-extract --skip-curate --dry-run" in output
    assert "--candidate-preview" not in output
    assert "--debug-tidal-lookup" not in output


def test_extract_help_explains_anchor_controls() -> None:
    result = runner.invoke(app, ["extract", "--help"])
    output = _normalise(result.output)

    assert result.exit_code == 0
    assert "ranked collection artists" in output
    assert "--anchors" in output
    assert "Try this many extra ranked artists" in output
    assert "crate-digger extract --anchors 25 --anchor-backfill 5 --sets-per-anchor 2" in output


def test_curate_help_explains_pending_candidates_and_run_context() -> None:
    result = runner.invoke(app, ["curate", "--help"])
    output = _normalise(result.output)

    assert result.exit_code == 0
    assert (
        "Evaluate pending candidates with the configured provider or the dry-run curator." in output
    )
    assert "Maximum pending candidates" in output
    assert "--no-run-context" in output


def test_lookup_tidal_help_explains_scope_and_debug_output() -> None:
    result = runner.invoke(app, ["lookup-tidal", "--help"])
    output = _normalise(result.output)

    assert result.exit_code == 0
    assert "without syncing a playlist" in output
    assert "--limit" in output
    assert "Show per-track lookup progress" in output
    assert "crate-digger lookup-tidal --dry-run --debug" in output


def test_recommendation_commands_and_context_selectors_are_exposed() -> None:
    root = _normalise(runner.invoke(app, ["--help"]).output)
    context = _normalise(runner.invoke(app, ["context-preview", "--help"]).output)
    replay = _normalise(runner.invoke(app, ["recommendation-replay", "--help"]).output)

    assert "recommendation-report" in root
    assert "recommendation-replay" in root
    assert "shadow-report" in root
    assert "run-log" in root
    assert "--run-id" in context
    assert "--cohort-id" in context
    assert "--latest" in replay

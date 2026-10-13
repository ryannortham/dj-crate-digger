"""Typer CLI. Every command runs non-interactively and supports --json."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from crate_digger.config import load_config
from crate_digger.services import Jobs, Services

app = typer.Typer(
    help="Crate Digger: DJ discovery ranked by your own reviews.", no_args_is_help=True
)
prefs_app = typer.Typer(help="Producer and DJ preferences.", no_args_is_help=True)
traits_app = typer.Typer(help="Owner-defined traits.", no_args_is_help=True)
settings_app = typer.Typer(help="Taste settings stored in the database.", no_args_is_help=True)
app.add_typer(prefs_app, name="prefs")
app.add_typer(traits_app, name="traits")
app.add_typer(settings_app, name="settings")

JsonOption = Annotated[bool, typer.Option("--json", help="Print JSON.")]
state: dict[str, Any] = {}


@app.callback()
def main(
    config: Annotated[
        Path | None, typer.Option("--config", "-c", help="Config file (default config.yaml).")
    ] = None,
) -> None:
    state["config"] = config


def services() -> Services:
    if "services" not in state:
        state["services"] = Services(load_config(state.get("config")))
    return state["services"]


def emit(data: Any, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(data, indent=2, default=str))
    else:
        typer.echo(_human(data))


def _human(data: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if isinstance(data, dict):
        lines = []
        for key, value in data.items():
            if isinstance(value, dict | list) and value:
                lines.append(f"{pad}{key}:")
                lines.append(_human(value, indent + 1))
            else:
                lines.append(f"{pad}{key}: {value}")
        return "\n".join(lines)
    if isinstance(data, list):
        return "\n".join(
            f"{pad}- " + _human(item, indent + 1).lstrip()
            if isinstance(item, dict)
            else f"{pad}- {item}"
            for item in data
        )
    return f"{pad}{data}"


def job(kind: str, params: dict[str, Any], as_json: bool) -> None:
    def progress(event: str, payload: dict[str, Any]) -> None:
        if not as_json:
            detail = " ".join(
                f"{k}={v}" for k, v in payload.items() if isinstance(v, str | int | float)
            )
            typer.echo(f"  {event} {detail}", err=True)

    run = Jobs(services()).run(kind, params, progress)
    emit(run, as_json)
    if run.get("status") == "failed":
        raise typer.Exit(1)
    if run.get("status") == "blocked":
        raise typer.Exit(2)


def fail(error: Exception) -> None:
    typer.echo(f"Error: {error}", err=True)
    raise typer.Exit(1)


@app.command()
def init(as_json: JsonOption = False) -> None:
    """Create or migrate the database."""
    emit({"database": str(services().db.path), "schema": services().db.migrate()}, as_json)


@app.command()
def status(as_json: JsonOption = False) -> None:
    """Counts, model state and recent runs."""
    emit(services().status(), as_json)


@app.command()
def sync(
    no_scan: Annotated[bool, typer.Option("--no-scan", help="Skip the music folder scan.")] = False,
    as_json: JsonOption = False,
) -> None:
    """Sync owned tracks from rekordbox and the music folder."""
    job("sync", {"scan": not no_scan}, as_json)


@app.command()
def anchors(limit: int = 20, as_json: JsonOption = False) -> None:
    """Show whom the next harvest would search, and why."""
    result = services().anchors(limit)
    if as_json:
        emit(result, True)
        return
    typer.echo(
        f"{'#':>3}  {'name':<24}{'pool':<9}{'score':>7}{'yield':>7}{'sets':>6}{'good':>6}  pref"
    )
    for rank, a in enumerate(result, start=1):
        typer.echo(
            f"{rank:>3}  {a['name'][:23]:<24}{a['pool']:<9}{a['score']:>7.2f}{a['yield']:>7.2f}"
            f"{a['sets']:>6}{a['good_finds']:>6}  {a['preference'] or ''}"
        )


@app.command()
def harvest(
    anchor: Annotated[
        list[str] | None, typer.Option("--anchor", "-a", help="Search these instead.")
    ] = None,
    interactive: Annotated[
        bool, typer.Option(help="Headed browser; wait for manual CAPTCHA solving.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Search anchors on 1001tracklists and store every track of new sets."""
    job("harvest", {"anchors": anchor or None, "interactive": interactive}, as_json)


@app.command("import-set")
def import_set_command(
    url: Annotated[str | None, typer.Option(help="1001tracklists set URL.")] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="Tracklist text file of 'Artist - Title' lines; - for stdin."),
    ] = None,
    title: Annotated[str | None, typer.Option(help="Set title, e.g. 'DJ @ Venue'.")] = None,
    as_json: JsonOption = False,
) -> None:
    """Import one set from a link or a pasted tracklist."""
    text = None
    if file:
        text = sys.stdin.read() if str(file) == "-" else file.read_text(encoding="utf-8")
    job("import-set", {"url": url, "text": text, "title": title}, as_json)


@app.command("import-v1")
def import_v1_command(path: Path, as_json: JsonOption = False) -> None:
    """Import people, preferences, sets and reviews from a v1 database (read-only)."""
    job("import-v1", {"path": str(path)}, as_json)


@app.command()
def queue(
    size: Annotated[int | None, typer.Option(help="Queue length.")] = None,
    intent: Annotated[
        str | None, typer.Option(help="One-off request, e.g. 'sunset set, deeper'. Not saved.")
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """The ranked review queue."""
    result = services().queue(size, intent)
    if as_json:
        emit(result, True)
        return
    for item in result["items"]:
        label = " [explore]" if item["exploration"] else ""
        typer.echo(
            f"{item['rank']:>3}. #{item['track_id']:<6} {item['score']:>7.3f}  "
            f"{item['artist']} - {item['title']}{label}"
        )
    typer.echo(
        f"{result['candidates']} candidates, {result['excluded']} excluded, "
        f"model v{result['model_version']}"
    )
    for note in result["notes"]:
        typer.echo(note)


@app.command()
def explain(track_id: int, as_json: JsonOption = False) -> None:
    """Score breakdown and facts for one track."""
    try:
        emit(services().explain(track_id), as_json)
    except KeyError as error:
        fail(error)


@app.command()
def review(
    track_id: int,
    verdict: Annotated[str, typer.Argument(help="up, down, dismiss or clear")],
    as_json: JsonOption = False,
) -> None:
    """Review a track; the model retrains afterwards."""
    try:
        emit(services().review(track_id, verdict), as_json)
    except (KeyError, ValueError) as error:
        fail(error)


@app.command()
def reviews(as_json: JsonOption = False) -> None:
    """All reviews, newest first."""
    emit(services().reviews(), as_json)


@app.command()
def train(as_json: JsonOption = False) -> None:
    """Retrain learned weights from reviews (judges reviewed tracks if Decisions is on)."""
    job("train", {}, as_json)


@app.command("eval")
def eval_command(
    no_decisions: Annotated[
        bool, typer.Option("--no-decisions", help="Code-only signals; no network.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Evaluation gate: per-signal AUC and leave-one-out model comparison."""
    run = Jobs(services()).run("eval", {"decisions": not no_decisions})
    if as_json or run["status"] != "done":
        emit(run, as_json)
        return
    report = run["result"]
    if not any(report["labels"].values()):
        fail(
            ValueError(f"No reviews in {services().db.path}; run import-v1 or review tracks first")
        )
    typer.echo(f"Labels: {report['labels']} (dismissed weight {report['dismissed_weight']})")
    typer.echo(f"{'signal':<20}{'AUC all':>10}{'AUC no-dismiss':>16}{'n':>6}")
    for row in report["signals"]:
        typer.echo(
            f"{row['signal']:<20}{_fmt(row['auc_all']):>10}"
            f"{_fmt(row['auc_without_dismissed']):>16}{row['n_all']:>6}"
        )
    typer.echo(f"{'LOO model':<20}{'AUC all':>10}{'AUC no-dismiss':>16}")
    for row in report["models"]:
        typer.echo(
            f"{row['model']:<20}{_fmt(row['loo_auc_all']):>10}"
            f"{_fmt(row['loo_auc_without_dismissed']):>16}"
        )
    for slot, row in report["queue_reviews"].items():
        typer.echo(f"Queue {slot}: {row['reviews']} reviews, thumbs-up rate {row['up_rate']:.0%}")
    if report["spend"]:
        typer.echo(f"Spend: {report['spend']}")


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


@app.command("tidal-login")
def tidal_login(as_json: JsonOption = False) -> None:
    """Log in to Tidal with a device link (works headless)."""
    job("tidal-login", {}, as_json)


@app.command("tidal-lookup")
def tidal_lookup(force: bool = False, as_json: JsonOption = False) -> None:
    """Match queue tracks to Tidal without touching the playlist."""
    job("tidal-lookup", {"force": force}, as_json)


@app.command("sync-tidal")
def sync_tidal(dry_run: bool = False, as_json: JsonOption = False) -> None:
    """Make the Tidal review playlist match the top of the queue."""
    job("sync-tidal", {"dry_run": dry_run}, as_json)


@app.command()
def runs(limit: int = 20, as_json: JsonOption = False) -> None:
    """Recent job runs."""
    emit(services().runs(limit), as_json)


@app.command()
def serve(
    host: Annotated[str | None, typer.Option()] = None,
    port: Annotated[int | None, typer.Option()] = None,
) -> None:
    """Run the HTTP API, review page and MCP server."""
    import uvicorn

    from crate_digger.api import create_app

    config = services().config
    uvicorn.run(
        create_app(services()),
        host=host or config.api.host,
        port=port or config.api.port,
        proxy_headers=True,
    )


@prefs_app.command("list")
def prefs_list(
    role: Annotated[str | None, typer.Option(help="producer or dj")] = None,
    as_json: JsonOption = False,
) -> None:
    emit(services().prefs(role), as_json)


@prefs_app.command("set")
def prefs_set(
    name: str,
    role: Annotated[str, typer.Argument(help="producer or dj")],
    preference: Annotated[str, typer.Argument(help="block, less, more or favourite")],
    as_json: JsonOption = False,
) -> None:
    try:
        emit(services().set_pref(name, role, preference), as_json)
    except ValueError as error:
        fail(error)


@prefs_app.command("clear")
def prefs_clear(name: str, role: str, as_json: JsonOption = False) -> None:
    try:
        emit(services().clear_pref(name, role), as_json)
    except KeyError as error:
        fail(error)


@traits_app.command("list")
def traits_list(as_json: JsonOption = False) -> None:
    emit(services().traits(), as_json)


@traits_app.command("set")
def traits_set(
    name: str,
    question: Annotated[str, typer.Option(help="Yes/no question about a track.")],
    weight: Annotated[float, typer.Option(min=-1, max=1)] = 0.0,
    exclude_above: Annotated[float | None, typer.Option(min=0, max=1)] = None,
    require_above: Annotated[float | None, typer.Option(min=0, max=1)] = None,
    as_json: JsonOption = False,
) -> None:
    """Create or update a trait."""
    try:
        emit(
            services().save_trait(
                name=name,
                question=question,
                weight=weight,
                exclude_above=exclude_above,
                require_above=require_above,
            ),
            as_json,
        )
    except ValueError as error:
        fail(error)


@traits_app.command("remove")
def traits_remove(name: str, as_json: JsonOption = False) -> None:
    try:
        emit(services().remove_trait(name), as_json)
    except KeyError as error:
        fail(error)


@settings_app.command("list")
def settings_list(as_json: JsonOption = False) -> None:
    emit(services().settings(), as_json)


@settings_app.command("set")
def settings_set(
    key: str,
    value: Annotated[str, typer.Argument(help="JSON value, or plain text for notes.")],
    as_json: JsonOption = False,
) -> None:
    try:
        parsed: Any = value if key == "notes" else json.loads(value)
    except json.JSONDecodeError:
        parsed = value
    try:
        emit(services().set_setting(key, parsed), as_json)
    except ValueError as error:
        fail(error)

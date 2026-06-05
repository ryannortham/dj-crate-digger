from __future__ import annotations

import json
import sys
from csv import DictWriter
from typing import Any

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

console = Console()

NUMERIC_COLUMNS = {
    "rank",
    "score",
    "sets",
    "discoveries",
    "tracks",
    "plays",
    "rated",
    "items",
    "value",
    "year",
    "rating",
}

MAX_WIDTHS = {
    "artist": 32,
    "title": 44,
    "selectors": 36,
    "affinity": 28,
    "tracklists": 88,
    "genres": 36,
    "reason": 100,
    "why": 96,
    "path": 80,
    "tidal_url": 60,
}

MULTI_VALUE_COLUMNS = {"selectors", "tracklists", "genres", "affinity"}
STATUS_STYLES = {
    "approved": "green",
    "rejected": "red",
    "failed": "yellow",
    "pending": "cyan",
    "productive": "green",
    "empty": "yellow",
    "aborted": "red",
    "error": "red",
    "yes": "green",
    "no": "red",
}


def emit_rows(
    rows: list[dict[str, Any]],
    output_format: str,
    *,
    title: str | None = None,
    caption: str | None = None,
) -> None:
    if output_format == "json":
        emit_json(rows)
        return
    if output_format == "csv":
        emit_csv(rows)
        return
    if output_format != "table":
        raise typer.BadParameter("format must be table, csv, or json")
    emit_table(rows, title=title, caption=caption)


def emit_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))


def emit_pretty_json(data: Any) -> None:
    emit_json(data)


def emit_csv(rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    writer = DictWriter(sys.stdout, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(
        {key: _csv_cell(value, header=key) for key, value in row.items()} for row in rows
    )


def emit_table(
    rows: list[dict[str, Any]],
    *,
    title: str | None = None,
    caption: str | None = None,
) -> None:
    if not rows:
        console.print("[dim]No rows[/dim]")
        return
    headers = list(rows[0].keys())
    table = Table(
        title=title,
        caption=caption,
        box=box.SIMPLE_HEAVY,
        expand=False,
        show_lines=False,
        header_style=_style("bold cyan"),
        border_style=_style("bright_black"),
        title_style=_style("bold"),
        caption_style=_style("dim"),
    )
    for header in headers:
        table.add_column(
            header.replace("_", " "),
            justify="right" if header in NUMERIC_COLUMNS else "left",
            no_wrap=header in NUMERIC_COLUMNS,
            overflow="fold",
            max_width=MAX_WIDTHS.get(header),
        )
    for row in rows:
        table.add_row(*[_render_cell(row.get(header), header=header) for header in headers])
    console.print(table)


def emit_cards(
    rows: list[dict[str, Any]],
    *,
    title_fields: tuple[str, str] = ("artist", "title"),
    label: str = "item",
    field_order: tuple[str, ...] | None = None,
    hidden_fields: tuple[str, ...] = (),
) -> None:
    if not rows:
        console.print("[dim]No rows[/dim]")
        return
    for row in rows:
        title = _card_title(row, title_fields, label)
        body = Table.grid(expand=True)
        body.add_column(ratio=1, no_wrap=True)
        body.add_column(ratio=5)
        for key, value in _ordered_items(row, field_order):
            if key in {
                "rank",
                "candidate_id",
                "canonical_key",
                *title_fields,
                *hidden_fields,
            } or value in (None, ""):
                continue
            body.add_row(_label_cell(key), _render_cell(value, header=key))
        console.print(
            Panel(
                body,
                title=title,
                title_align="left",
                expand=True,
                box=box.ROUNDED,
                border_style=_panel_style(row),
            )
        )


def _ordered_items(
    row: dict[str, Any], field_order: tuple[str, ...] | None
) -> list[tuple[str, Any]]:
    if not field_order:
        return list(row.items())
    ordered = [(key, row[key]) for key in field_order if key in row]
    ordered.extend((key, value) for key, value in row.items() if key not in field_order)
    return ordered


def print_line(message: str) -> None:
    console.print(message)


def emit_section(step: int, title: str) -> None:
    console.print(f"\n[bold]{step}. {title}[/bold]")


def emit_success(message: str) -> None:
    console.print(f"   {message}")


def _card_title(row: dict[str, Any], title_fields: tuple[str, str], label: str) -> str:
    rank = row.get("rank")
    left = _cell(row.get(title_fields[0]), header=title_fields[0])
    right = _cell(row.get(title_fields[1]), header=title_fields[1])
    prefix = f"{label} {rank}" if rank not in (None, "") else label
    return f"{prefix}: {left} - {right}"


def _colour_enabled() -> bool:
    return bool(console.color_system) and not bool(console.no_color)


def _style(style: str) -> str:
    return style if _colour_enabled() else ""


def _panel_style(row: dict[str, Any]) -> str | None:
    decision = str(row.get("decision") or row.get("outcome") or "").lower()
    return _style(STATUS_STYLES.get(decision, "bright_black"))


def _label_cell(key: str) -> Text:
    label = key.replace("_", " ")
    if key == "tidal_match_score":
        label = "tidal score"
    return Text(label, style=_style("bold bright_black"))


def _render_cell(value: Any, *, header: str | None = None) -> Text:
    raw = _cell(value, header=header)
    
    # Handle direct Tidal URL
    if header == "tidal_url" and raw and raw.startswith("http"):
        text = Text(raw)
        if _colour_enabled():
            text.stylize(f"link {raw} underline cyan")
        return text

    # Handle multi-line tracklist Title (URL) links
    if header == "tracklists" and isinstance(value, list):
        text = Text()
        for i, item in enumerate(value):
            if _colour_enabled():
                title = item["title"]
                url = item["url"]
                text.append(title, style=f"link {url} underline cyan")
            else:
                text.append(f"{item['title']} ({item['url']})")
            if i < len(value) - 1:
                text.append("\n")
        return text
            
    text = Text(raw)
    style = _cell_style(value, header=header)
    if style:
        text.stylize(style)
    return text


def _cell_style(value: Any, *, header: str | None = None) -> str | None:
    if not _colour_enabled():
        return None
    text = str(value).strip().lower()
    if header in {"decision", "status", "outcome", "approved", "exists"}:
        return STATUS_STYLES.get(text)
    if header == "score":
        try:
            score = int(value)
        except (TypeError, ValueError):
            return None
        if score >= 80:
            return "green"
        if score >= 65:
            return "yellow"
        return "red"
    if header == "rank":
        return "cyan"
    return None


def _cell(value: Any, *, header: str | None = None) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, (list, tuple, set)):
        separator = "\n" if header in MULTI_VALUE_COLUMNS else "; "
        return separator.join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True)
    text = str(value)
    text = Text.from_markup(text).plain
    if header in MULTI_VALUE_COLUMNS:
        return _split_multi_value_text(text)
    return text


def _split_multi_value_text(text: str) -> str:
    if " +" in text:
        prefix, suffix = text.rsplit(" +", maxsplit=1)
        parts = [part.strip() for part in prefix.split(";") if part.strip()]
        if suffix.strip():
            parts.append(f"+{suffix.strip()}")
        return "\n".join(parts)
    return "\n".join(part.strip() for part in text.split(";") if part.strip())


def _csv_cell(value: Any, *, header: str | None = None) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple, set)):
        separator = " | " if header in MULTI_VALUE_COLUMNS else "; "
        return separator.join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return Text.from_markup(str(value)).plain

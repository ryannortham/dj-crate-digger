"""Readable summaries for the CLI. `--json` prints the full result instead."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any


def _cell(value: Any, width: int = 50) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.3f}"
    if isinstance(value, dict | list):
        value = json.dumps(value)
    text = str(value)
    return text if len(text) <= width else text[: width - 1] + "…"


def table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "(none)"
    text = [[_cell(value) for value in row] for row in rows]
    right = [
        all(
            value is None or (isinstance(value, int | float) and not isinstance(value, bool))
            for value in (row[index] for row in rows)
        )
        for index in range(len(headers))
    ]
    widths = [max(len(h), *(len(row[i]) for row in text)) for i, h in enumerate(headers)]

    def line(values: list[str]) -> str:
        cells = (
            value.rjust(width) if is_right else value.ljust(width)
            for value, width, is_right in zip(values, widths, right, strict=True)
        )
        return "  ".join(cells).rstrip()

    return "\n".join([line(headers), *(line(row) for row in text)])


def fields(pairs: dict[str, Any]) -> str:
    width = max(len(key) for key in pairs)
    return "\n".join(f"{key.ljust(width)}  {_cell(value, 200)}" for key, value in pairs.items())


def names_list(data: dict) -> str:
    return table(
        ["Artist", "Merged variants"],
        [[r["name"], ", ".join(r["variants"])] for r in data["items"]],
    )


def names_change(data: dict) -> str:
    return fields(
        {
            "Artist": data["name"],
            **({"Removed variant": data["variant"]} if data.get("variant") else {}),
            "Applied": data["applied"],
            "Changed tracks": len(data["credit_changes"]),
            "Conflicts": data["conflicts"],
            "Backup": data.get("backup"),
        }
    )


def _popularity(directions: dict[str, str]) -> str:
    return ", ".join(f"{name} {direction}" for name, direction in directions.items()) or (
        "no popularity signals"
    )


def status(data: dict) -> str:
    reviews = ", ".join(f"{verdict} {count}" for verdict, count in data["reviews"].items())
    model = data["model"]
    judge = data["judge"]
    parts = [
        fields(
            {
                "Owned tracks": data["owned_tracks"],
                "Candidates": data["candidates"],
                "Tracklists": data["tracklists"],
                "Reviews": reviews,
                "Model": f"v{model['version']} {model['status']}, "
                + _popularity(model["popularity"]),
                "Judge": ("on, " if judge["enabled"] else "off, ")
                + judge["label"]
                + (" ready" if judge["ready"] else " not ready"),
            }
        ),
        "\nRecent runs:",
        runs_list(data["last_runs"]),
    ]
    if data["next_steps"]:
        parts += ["\nNext steps:", *(f"- {step}" for step in data["next_steps"])]
    return "\n".join(parts)


def digs_show(data: dict) -> str:
    rows = [
        [r["person_id"], r["name"], r["status"], len(r["sets"]), r.get("verdict") or ""]
        for r in data["selectors"]
        if r["included"] and not r["removed"] and r.get("in_batch", True)
    ]
    return table(["id", "selector", "status", "sets", "feedback"], rows) + (
        f"\n{data.get('selector_count', 0)} selectors, {data.get('set_count', 0)} prepared sets."
    )


def sync(data: dict) -> str:
    if data.get("dry_run"):
        reads = "; ".join(f"{c['label']}: {c['reads']}" for c in data["collection"].values())
        return f"Collection sync would read {reads or 'nothing'}.\n\n" + tracklists_fetch(
            data["tracklists"]
        )
    text = collection_sync(data["collection"]) + "\n\n" + tracklists_fetch(data["tracklists"])
    if queue := data.get("queue"):
        text += f"\n\n{queue['total']} current recommendations updated."
        if queue.get("assessment", {}).get("withheld", 0):
            text += assessment_notice(queue["assessment"])
    if skipped := data.get("ranking_skipped") or data.get("crate_skipped"):
        text += f"\n\n{skipped}"
    return text + enrichment_summary(data)


def assessment_notice(assessment: dict) -> str:
    withheld = assessment["withheld"]
    deferred = assessment.get("deferred", 0)
    if deferred:
        return f" {withheld} awaiting assessment; {deferred} outside this dig's refresh budget. Retry failed targets with assessments retry."
    return f" {withheld} awaiting assessment; retry with assessments retry."


def collection_sync(data: dict) -> str:
    parts = [
        f"{c['tracks']} from {c['label']} ({c['source']})"
        for c in data["collections"].values()
        if c["status"] == "done"
    ]
    return f"{data['owned_tracks']} owned tracks: {', '.join(parts) or 'no collection read'}."


def tracklists_fetch(data: dict) -> str:
    sources = list(data["sources"].values())
    if not sources:
        return "No tracklist source is enabled; see `integrations list`."
    if data.get("dry_run") or data.get("prepared"):
        return "\n\n".join(_fetch_plan(source) for source in sources)
    blocks = [_fetch_result(source) for source in sources]
    if len(sources) > 1:
        blocks.append(
            f"{data['tracklists']} new tracklists, {data['tracks']} tracks stored in all."
        )
    return "\n\n".join(blocks)


def _fetch_plan(data: dict) -> str:
    lines = [f"{data['label']}:"]
    feeds = [
        [f["feed"], f["label"], "due" if f["due"] else "cooling", f["checked_at"]]
        for f in data.get("feeds", [])
    ]
    if not data["plan"] and not feeds:
        return f"{data['label']}: no people to search and no followed feeds."
    lines.append(
        f"Would search in this order, stopping once {data['stop_after']} people yield tracklists. "
        "No source searches are performed in this view."
    )
    rows = [
        [
            rank,
            entry["name"],
            entry["pool"],
            entry.get("score"),
            entry.get("collection"),
            entry.get("preference") or "",
        ]
        for rank, entry in enumerate(data["plan"], start=1)
    ]
    headers = ["#", "name", "pool", "score", "collection", "pref"]
    blocks = [*lines, table(headers, rows)] if rows else lines
    if feeds:
        blocks += ["Followed feeds:", table(["feed", "label", "state", "last read"], feeds)]
    return "\n".join(blocks)


def _fetch_result(data: dict) -> str:
    if "searched" not in data:
        return f"{data['label']}: {data['status']}, {data.get('reason', '')}".rstrip(", ")
    rows = [
        [c["artist"], c["outcome"], c.get("loaded"), c.get("known"), c.get("old"), c.get("undated")]
        for c in data["searched"]
    ]
    feeds = [[f["label"], f["outcome"], f["tracks"]] for f in data.get("feeds", [])]
    summary = (
        f"{data['label']}: {data['tracklists']} new tracklists, {data['tracks']} tracks stored "
        f"({data.get('unidentified_tracks', 0)} unidentified)."
    )
    if data.get("reason"):
        summary += f" Stopped: {data['reason']}"
    headers = ["search target", "outcome", "loaded", "known", "old", "undated"]
    blocks = [table(headers, rows)] if rows else []
    if feeds:
        blocks.append(table(["feed", "outcome", "tracks"], feeds))
    return "\n".join([*blocks, summary])


def tracklists_add(data: dict) -> str:
    return (
        f"Stored tracklist #{data['tracklist_id']}: {data['title']} "
        f"({data['tracks']} tracks, {data['owned']} owned)."
    )


def tracklists_list(rows: list[dict]) -> str:
    return table(
        ["id", "kind", "recorded", "tracks", "owned", "title"],
        [
            [s["id"], s["kind"], (s["recorded_at"] or "")[:10], s["tracks"], s["owned"], s["title"]]
            for s in rows
        ],
    )


def feeds_list(data: dict) -> str:
    followed = table(
        ["source", "feed", "kind", "label", "last read", "outcome"],
        [
            [
                f["source"],
                f["feed"],
                f["kind"],
                f["label"],
                (f["checked_at"] or "")[:16],
                f["outcome"],
            ]
            for f in data["followed"]
        ],
    )
    lines = ["Following:", followed]
    if "available" in data:
        rows = [[f["source"], f["feed"], f["kind"], f["label"]] for f in data["available"]]
        lines += ["\nAvailable:", table(["source", "feed", "kind", "label"], rows)]
    return "\n".join(lines)


def queue_list(data: dict) -> str:
    rows = [
        [
            item["rank"],
            item["track_id"],
            item["score"],
            f"{item['artist']} - {item['title']}",
            "explore" if item["exploration"] else "",
        ]
        for item in data["items"]
    ]
    lines = [
        table(["#", "id", "score", "track", ""], rows),
        f"{data['candidates']} candidates, {data['excluded']} excluded, "
        f"{data.get('assessment', {}).get('not_recommended', 0)} not recommended, "
        f"model v{data['model_version']}, judge {'on' if data['judge'] else 'off'}.",
        *data["notes"],
    ]
    if data.get("assessment", {}).get("withheld", 0):
        lines.append(assessment_notice(data["assessment"]).strip())
    if data.get("spend") and (data["spend"]["requests"] or data["spend"]["errors"]):
        lines.append(_spend(data["spend"]))
    return "\n".join(lines)


def _spend(spend: dict) -> str:
    if spend.get("unavailable"):
        return (
            f"Judge unavailable, so no score has fit: {spend['unavailable']}. "
            f"Stopped after {spend['errors']} failed requests."
        )
    text = f"Judge spend: {spend['requests']} requests, ${spend['usd']}"
    if spend["errors"]:
        text += f", {spend['errors']} errors (first: {spend['first_error']})"
    return text


def integrations_list(rows: list[dict]) -> str:
    lines = [
        table(
            ["kind", "name", "label", "enabled", "capabilities"],
            [
                [i["kind"], i["name"], i["label"], i["enabled"], ", ".join(i["capabilities"])]
                for i in rows
            ],
        )
    ]
    hints = [f"- {i['label']}: {hint}" for i in rows for hint in i["hints"]]
    if hints:
        lines += ["\nSetup:", *hints]
    access = [
        f"- {item['label']} · {feature['label']}: {feature['status']}"
        + (f" ({feature['detail']})" if feature.get("detail") else "")
        for item in rows
        for feature in item.get("connection", {}).get("features", [])
    ]
    if access:
        lines += ["\nAccess:", *access]
    return "\n".join(lines)


def tracks_show(data: dict) -> str:
    head = f"#{data['track_id']} {data['artist']} - {data['title']}: score {data['score']:.3f}"
    if data["excluded"]:
        head += f", excluded ({data['excluded']})"
    elif data.get("recommended") is False:
        head += ", not recommended (taste score is neutral or negative)"
    elif data.get("recommendation_score") is not None:
        head += f", recommendation score {data['recommendation_score']:.3f}"
    if data["review"]:
        head += f", reviewed {data['review']}"
    if data["owned"]:
        head += ", owned"
    contributions = table(
        ["contribution", "value"], [[k, v] for k, v in data["contributions"].items()]
    )
    facts = data["facts"]
    shown = {
        "Sets": facts["sets"],
        "Charts and playlists": "; ".join(facts["charts"]) or "-",
        **{signal["label"]: signal["value"] for signal in facts["signals"]},
        "Last seen": facts["last_seen"],
        "DJs": "; ".join(facts["djs"]) or "-",
        "Events": "; ".join(facts["events"]) or "-",
        "Genres": "; ".join(facts["genres"]) or "-",
        "Owned alongside": "; ".join(facts["co_played_owned"]) or "-",
        **{link["label"]: link["url"] for link in facts["links"]},
    }
    appearances = table(
        ["kind", "counted", "date", "curators", "event", "title", "url"],
        [
            [
                a["kind"],
                "yes" if a["counted"] else "no",
                a["recorded_at"],
                "; ".join(a["curators"]),
                a["event"],
                a["title"],
                a["url"],
            ]
            for a in data["appearances"]
        ],
    )
    return f"{head}\n\n{contributions}\n\n{fields(shown)}\n\nAppearances:\n{appearances}"


def tracks_review(data: dict) -> str:
    track = f"#{data['track_id']} {data['artist']} - {data['title']}"
    model = data["model"]
    done = (
        f"Cleared the review of {track}"
        if data["verdict"] == "clear"
        else (f"Recorded {data['verdict']} for {track}")
    )
    return f"{done}. Model v{model['version']} {model['status']}."


def prefs_list(rows: list[dict]) -> str:
    return table(
        ["name", "role", "preference"], [[p["name"], p["role"], p["preference"]] for p in rows]
    )


def settings_list(data: dict) -> str:
    return fields(data)


def integrations_login(data: dict) -> str:
    return data.get("message") or ("Logged in." if data["logged_in"] else "Login did not complete.")


def enrichment_summary(data: dict) -> str:
    report = data.get("enrichment")
    if not report:
        return ""
    text = f"\nArtwork: {report.get('used', 0)}/{report.get('budget', 0)} catalogue requests; {report.get('failed', 0)} failed, {report.get('deferred', 0)} deferred."
    if report.get("error"):
        text += f" {report['error']}"
    return text


def links_match(data: dict) -> str:
    return (
        "\n".join(
            f"{p['label']}: linked {p['matched']} of {p['checked']} queue tracks searched; "
            f"{p.get('missed', 0)} missed, {p.get('unavailable', 0)} missing references, "
            f"{p.get('replaced', 0)} replaced, {p.get('failed', 0)} failed, "
            f"{p.get('invalidated', 0)} invalidated, {p.get('deferred', 0)} deferred."
            for p in data["providers"].values()
        )
        or "No provider is enabled; see `integrations list`."
    ) + enrichment_summary(data)


def model_train(data: dict) -> str:
    labels = ", ".join(f"{verdict} {count}" for verdict, count in data["labels"].items())
    lines = [
        f"Model v{data['version']} {data['status']}; reviews: {labels or 'none'}; "
        f"{_popularity(data['popularity'])}.",
        table(["weight", "value"], [["bias", data["bias"]], *data["weights"].items()]),
    ]
    if data.get("validation"):
        lines.append(_model_validation(data["validation"]))
    if data.get("spend") and (data["spend"]["requests"] or data["spend"]["errors"]):
        lines.append(_spend(data["spend"]))
    return "\n".join(lines)


def model_eval(data: dict) -> str:
    lines = [
        f"Reviews: {data['labels']} (dismissed weight {data['dismissed_weight']})",
        table(
            ["signal", "AUC all", "AUC no-dismiss", "n"],
            [
                [r["signal"], r["auc_all"], r["auc_without_dismissed"], r["n_all"]]
                for r in data["signals"]
            ],
        ),
        table(
            ["LOO model", "AUC all", "AUC no-dismiss"],
            [
                [r["model"], r["loo_auc_all"], r["loo_auc_without_dismissed"]]
                for r in data["models"]
            ],
        ),
    ]
    if data.get("validation"):
        lines.append(_model_validation(data["validation"]))
    for slot, row in data["queue_reviews"].items():
        lines.append(f"Queue {slot}: {row['reviews']} reviews, thumbs-up rate {row['up_rate']:.0%}")
    if data.get("spend") and (data["spend"]["requests"] or data["spend"]["errors"]):
        lines.append(_spend(data["spend"]))
    factual = data.get("outcomes", {})
    lines.append(f"Observed collection adoptions: {factual.get('observed_adoptions', 0)}")
    for cohort, row in factual.get("cohorts", {}).items():
        lines.append(
            f"{cohort}: {row['logical_tracks']} logical tracks, {row['reviewed']} reviewed, "
            f"{row['unknown']} unknown; {row['adopted_within_90_days']}/"
            f"{row['mature_90_day_tracks']} adopted in mature 90-day cohorts"
        )
    lines.append("Descriptive chronology; unknowns are not dislikes. Purchases are not labels.")
    return "\n".join(lines)


def _model_validation(validation: dict) -> str:
    reasons = {
        "insufficient_explicit_reviews": "Baseline retained: need at least three likes and three dislikes; skips do not count as dislikes.",
        "missing_cached_fit": "Baseline retained: some reviewed tracks have no cached fit answer.",
        "no_reliable_improvement": "Baseline retained: learned weights did not reliably improve held-out explicit reviews.",
        "improved_held_out_reviews": "Learned weights passed the held-out explicit-review gate.",
    }
    return (
        reasons.get(validation.get("reason"), "")
        + " This checks weights on frozen answers, not end-to-end recommendation quality."
    )


def runs_list(rows: list[dict]) -> str:
    return table(
        ["id", "kind", "status", "started", "detail"],
        [
            [
                run["id"],
                run["kind"],
                run["status"],
                (run["started_at"] or "")[:19].replace("T", " "),
                run["error"] or run["result"].get("reason") or "",
            ]
            for run in rows
        ],
    )


def runs_show(run: dict) -> str:
    head = f"Run #{run['id']} {run['kind']}: {run['status']}"
    if run["params"]:
        params = ", ".join(
            f"{k}={v}" for k, v in run["params"].items() if k != "text" and v is not None
        )
        head += f" ({params})" if params else ""
    lines = [head]
    if run["error"]:
        lines.append(run["error"])
    if run.get("events_truncated"):
        lines.append("Earlier progress expired; showing the retained event tail.")
    for event in run.get("events", []):
        lines.append(f"{event['recorded_at']} (+{event['elapsed']:g}s) {event['line']}")
    render = RESULTS.get(run["kind"])
    if run["result"] and render:
        try:
            lines.append(render(run["result"]))
        except (KeyError, TypeError):
            # Runs recorded by an older version keep their result shape.
            lines.append(json.dumps(run["result"], indent=2, default=str))
    return "\n".join(lines)


def diagnostics_show(report: dict) -> str:
    lines = [
        f"Diagnostics: {report['status']} (schema {report['schema']}; expected {report['expected_schema']})"
    ]
    for check in report["checks"]:
        lines.append(f"{check['name']}: {check['status']}")
        lines.append(json.dumps(check["details"], ensure_ascii=False))
    return "\n".join(lines)


def tracks_history(data: dict) -> str:
    rows = [
        [
            r["reviewed_at"],
            r["track_id"],
            f"{r['artist']} - {r['title']}",
            r["verdict"],
            r.get("current_verdict") or "unreviewed",
        ]
        for r in data["items"]
    ]
    return table(["when", "track id", "track", "then", "now"], rows) + (
        f"\n{data['total']} review events; offset {data['offset']}."
    )


def identity_repair(data: dict) -> str:
    lines = [
        "Identity repair: " + ("applied" if data["applied"] else "preview"),
        f"{data['key_changes']} key changes; {len(data['credit_changes'])} credit changes; "
        f"{len(data['equivalent_tracks'])} equivalent recording groups.",
    ]
    for key in (
        "ambiguous_tracks",
        "observation_collisions",
        "tracklist_conflicts",
        "review_conflicts",
        "link_conflicts",
        "preference_conflicts",
        "preference_moves",
    ):
        if data.get(key):
            lines.append(f"{key}: {data[key]}")
    if data.get("backup"):
        lines.append(f"Backup: {data['backup']}")
    lines.extend(data["limitations"])
    return "\n".join(lines)


def links_backfill(data: dict) -> str:
    return (
        f"{data['provider']}: found references for {data['found']} of {data['checked']} tracks; "
        f"{data['failed']} failed ({data['status']})."
    )


def artwork_show(data: dict) -> str:
    return (
        table(
            ["Track", "Provider", "Cover"],
            [
                [t["track_id"], link["provider"], link.get("artwork_url")]
                for t in data["items"]
                for link in t["links"]
            ],
        )
        + "\n"
        + table(
            ["Person", "Provider", "Portrait"],
            [
                [p["name"], image["provider"], image["url"]]
                for p in data["people"]
                for image in p["artwork"]
            ],
        )
    )


RESULTS: dict[str, Callable[[Any], str]] = {
    "digs-prepare": lambda data: digs_show(data["dig"]),
    "digs-start": sync,
    "assessments-retry": lambda data: queue_list(data["queue"]),
    "identity-repair": identity_repair,
    "sync": sync,
    "collection-sync": collection_sync,
    "tracklists-fetch": tracklists_fetch,
    "tracklists-add": tracklists_add,
    "model-train": model_train,
    "model-eval": model_eval,
    "links-match": links_match,
    "artwork-enrich": enrichment_summary,
    "links-backfill": links_backfill,
    "integrations-login": integrations_login,
    "integrations-check": lambda data: f"{data['label']}: {data['message']}",
}


def tracks_reviewed(result: dict) -> str:
    rows = [
        f"{r['track_id']}  {r['artist']} - {r['title']}  {r['verdict']}  {r['reviewed_at']}"
        for r in result["items"]
    ]
    return "\n".join(rows + [f"{result['total']} reviewed tracks; offset {result['offset']}."])


def people_add(result: dict) -> str:
    return f"Saved artist {result['name']} (ID {result['person_id']})."


def people_list(result: dict) -> str:
    rows = [
        f"{r['person_id']}  {r['name']} ({r['role']})  {r['preference'] or 'neutral'}; "
        f"{r['liked_tracks']} liked, {r['owned_tracks']} owned, {r['tracklists']} tracklists"
        for r in result["items"]
    ]
    return "\n".join(rows + [f"{result['total']} people and roles; offset {result['offset']}."])


def people_show(result: dict) -> str:
    lines = [f"{result['name']} ({result['role']}) — {result['preference'] or 'neutral'}"]
    lines.extend(
        f"{r['title']}  {r['recorded_at'] or 'undated'}  {r['url']}"
        for r in result["tracklists"]["items"]
    )
    lines.append(tracks_reviewed(result["reviews"]))
    return "\n".join(lines)


def outcomes_history(data: dict) -> str:
    return (
        "\n".join(
            f"{i['observed_at']} {i['event']} track {i['track_id']}: "
            f"{i.get('classification') or i.get('verdict') or i.get('basis', {}).get('type', '')}"
            for i in data["items"]
        )
        or "No outcome observations recorded."
    )


def people_search(result: dict) -> str:
    text = table(
        ["Person", "Provider", "Profile"],
        [
            [p["name"], p.get("provider_label", "Library"), p.get("profile_url")]
            for p in result["items"]
        ],
    )
    return "\n".join([text, *(e["message"] for e in result.get("errors", []))])


def people_history(result: dict) -> str:
    return table(
        ["Person", "Last dig", "Sets", "Recommendations", "Next search"],
        [
            [
                p["name"],
                p["completed_at"],
                len(p["sets"]) if p["sets"] is not None else None,
                len(p["recommendations"]) if p["recommendations"] is not None else None,
                p["waiting_until"],
            ]
            for p in result["items"]
        ],
    )


def affinities_show(result: dict) -> str:
    lines = [f"{result['name']} (person {result['person_id']})"]
    for role, data in result["roles"].items():
        lines.append(
            f"{role}: {data['value']:+.6g} (automatic {data['automatic']:+.6g}; "
            f"adjustment {data['adjustment']:+.6g}; {data['likes']} likes, {data['dislikes']} dislikes)"
        )
    lines.append(
        f"Collection: {result['collection_song_count']} recordings; "
        f"average lifetime plays {result['average_plays_per_song']}"
    )
    return "\n".join(lines)


def downloads_list(result: dict) -> str:
    rows = []
    for item in result["items"]:
        job = item.get("download") or item
        rows.append(
            [
                item["track_id"],
                item.get("artist"),
                item.get("title"),
                job.get("status", item.get("download_reason") or "ready"),
                job.get("id"),
            ]
        )
    output = table(["Track", "Artist", "Title", "Status", "Job"], rows)
    return output + (f"\n{result['unavailable']}" if result.get("unavailable") else "")


def downloads_show(result: dict) -> str:
    lines = [f"Download {result['id']}: {result['status']} ({result['stage']})"]
    for stage, detail in result["detail"].get("stages", {}).items():
        lines.append(f"{stage}: {detail['status']}")
    if result.get("error"):
        lines.append(result["error"])
    if path := result["detail"].get("import", {}).get("path"):
        lines.append(f"Library file: {path}")
    return "\n".join(lines)


def downloads_add(result: dict) -> str:
    return table(
        ["Track", "Outcome", "Job"],
        [
            [
                item["track_id"],
                item.get("reason") or item["job"]["status"],
                (item.get("job") or {}).get("id"),
            ]
            for item in result["items"]
        ],
    )

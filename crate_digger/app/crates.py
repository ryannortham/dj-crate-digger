"""Stored recommendation snapshots and factual verdict history."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from crate_digger.app import outcomes
from crate_digger.app.reads import page
from crate_digger.judging.judge import Judge
from crate_digger.judging.questions import intent_question
from crate_digger.providers import artwork
from crate_digger.ranking.cards import assessment_card
from crate_digger.ranking.corpus import Corpus
from crate_digger.text.timeutil import now

if TYPE_CHECKING:
    from crate_digger.app.progress import Progress
    from crate_digger.app.services import Services


def url(services: Services, crate_id: int) -> str:
    return f"{services.config.api.base_url.rstrip('/')}/crates/{crate_id}"


def show(services: Services, crate_id: int) -> dict:
    with services.db.connect() as conn:
        result = services.db.crates.get(conn, crate_id)
        corpus = Corpus(
            conn,
            services.db.settings.taste(conn),
            signals=services.signals(),
            providers={p.name: p.label for p in services.providers()},
        )
    result["review_conflicts"] = corpus.review_conflicts
    result["url"] = url(services, crate_id)
    for item in result["items"]:
        track_id = item["track_id"]
        item.update(
            {
                "crate_id": crate_id,
                "verdict": corpus.reviews.get(track_id),
                "owned": corpus.owned(track_id),
                "facts": corpus.facts(track_id),
                "links": corpus.links(track_id),
            }
        )
    return result


def save(services: Services, kind: str, name: str | None, request: dict, items: list[dict]) -> dict:
    with services.db.connect() as conn:
        crate_id = services.db.crates.save(
            conn,
            name or f"{'Discovery' if kind == 'regular' else 'Requested'} · {now()[:10]}",
            kind,
            request,
            items,
        )
    return show(services, crate_id)


def create(
    services: Services,
    name: str | None = None,
    intent: str | None = None,
    selector: str | None = None,
    event: str | None = None,
    genre: str | None = None,
    limit: int | None = None,
    progress: Progress | None = None,
) -> dict:
    if limit is not None and not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    intent, selector, event, genre = [
        v.strip() if v else None for v in (intent, selector, event, genre)
    ]
    if not any((intent, selector, event, genre)):
        if limit is None:
            with services.db.read() as conn:
                limit = services.db.settings.taste(conn).queue_size
        queue = services.queue_list(limit, progress=progress)
        if (queue.get("spend") or {}).get("errors"):
            raise ValueError("Assessment failed; cached successes retained, no crate saved")
        if not queue["items"]:
            raise ValueError("No eligible recommendations to save")
        result = save(services, "regular", name, {}, queue["items"])
        enrichment = artwork.optional(services, [i["track_id"] for i in result["items"]], progress)
        return show(services, result["id"]) | {"spend": queue["spend"], "enrichment": enrichment}
    judge = services.judge(progress=progress)
    ranker = services.ranker(judge)
    size = limit if limit is not None else ranker.settings.queue_size
    if not 1 <= size <= 500:
        raise ValueError("limit must be between 1 and 500")
    if intent and (ranker.judge is None or not ranker.judge.available):
        raise ValueError("Intent needs music assessment; the judge is unavailable or disabled")
    corpus = ranker.corpus
    matching = set()
    for list_id, tracklist in corpus.tracklists.items():
        if selector and selector.casefold() not in {
            corpus.people[p].casefold() for p in corpus.curators.get(list_id, [])
        }:
            continue
        if event and not any(
            event.casefold() in (tracklist[key] or "").casefold() for key in ("event", "title")
        ):
            continue
        if genre and (
            tracklist["kind"] != "set"
            or genre.casefold() not in {g.casefold() for g in tracklist["genres"]}
        ):
            continue
        matching.add(list_id)
    candidates = [
        t
        for t in corpus.candidates()
        if matching.intersection(corpus.counted(t)) and not ranker.score(t).excluded
    ]
    if not candidates:
        raise ValueError(
            "No matching unowned, unreviewed tracks in stored tracklists; fetch or add tracklists first"
        )
    judged = ranker.judgements(candidates)
    intent_spend = None
    if intent:
        if judge.unavailable:
            raise ValueError(f"Intent could not be applied: {judge.unavailable}")
        intent_judge = Judge(
            services.db,
            judge.backend,
            offline=judge.offline,
            persist=judge.persist,
            workers=judge.workers,
            progress=progress,
        )
        question = intent_question(intent)
        requests = [(t, assessment_card(corpus, t), [question]) for t in candidates]
        answers = intent_judge.ask_many(requests)
        intent_spend = intent_judge.spend()
        if any(answer.get("intent") is None for answer in answers) or intent_judge.errors:
            reason = intent_judge.unavailable or next(
                iter(intent_judge.errors), "missing or refused answers"
            )
            raise ValueError(f"Intent could not be applied: {reason}; no crate was saved")
        for track_id, answer in zip(candidates, answers, strict=True):
            judged[track_id] |= answer
    scored = [ranker.score(t, judged[t]) for t in candidates]
    ranked = sorted(
        (item for item in scored if not item.excluded), key=lambda i: (-i.score, i.track_id)
    )
    items = [
        item.as_dict() | {"rank": rank, "exploration": False}
        for rank, item in enumerate(ranked[:size], start=1)
    ]
    request = {
        "intent": intent,
        "selector": selector,
        "event": event,
        "genre": genre,
        "limit": size,
    }
    outcomes.assessments(ranker)
    result = save(services, "requested", name, request, items)
    spend = judge.spend()
    if intent_spend:
        for key in ("requests", "input_tokens", "errors"):
            spend[key] += intent_spend[key]
        spend["usd"] = round(spend["usd"] + intent_spend["usd"], 4)
        spend["first_error"] = spend["first_error"] or intent_spend["first_error"]
        spend["unavailable"] = spend["unavailable"] or intent_spend["unavailable"]
    enrichment = artwork.optional(services, [i["track_id"] for i in items], progress)
    return show(services, result["id"]) | {"spend": spend, "enrichment": enrichment}


def history(
    services: Services,
    track_id: int | None = None,
    month: str | None = None,
    verdict: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    page([], limit, offset)
    if month is not None and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValueError("month must be YYYY-MM")
    if verdict not in (None, "up", "down", "dismiss", "clear"):
        raise ValueError("verdict must be up, down, dismiss or clear")
    clauses, params = [], []
    for column, value in (
        ("h.track_id", track_id),
        ("substr(h.reviewed_at, 1, 7)", month),
        ("h.verdict", verdict),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            params.append(value)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with services.db.connect() as conn:
        if track_id is not None and services.db.tracks.get(conn, track_id) is None:
            raise KeyError(f"No track {track_id}")
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT h.*, t.artist, t.title, r.verdict AS current_verdict FROM review_history h "
                "JOIN tracks t ON t.id = h.track_id LEFT JOIN reviews r ON r.track_id = h.track_id "
                f"{where} ORDER BY h.reviewed_at DESC, h.id DESC",
                params,
            )
        ]
        corpus = Corpus(conn, services.db.settings.taste(conn))
        for row in rows:
            row["current_verdict"] = corpus.reviews.get(row["track_id"])
            row["identity"] = corpus.identity.describe(row["track_id"])
        months = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT substr(reviewed_at, 1, 7) FROM review_history ORDER BY 1 DESC"
            )
        ]
    latest = {}
    for row in rows:
        latest.setdefault(row["track_id"], row)
    then = {v: 0 for v in ("up", "down", "dismiss", "clear")}
    current = {v: 0 for v in ("up", "down", "dismiss", "unreviewed")}
    for row in latest.values():
        then[row["verdict"]] += 1
        current[row["current_verdict"] or "unreviewed"] += 1
    return page(rows, limit, offset) | {"months": months, "summary": {"then": then, "now": current}}

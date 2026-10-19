"""Batched absolute person scores, exact-input cache reads and whole-source fallback."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import replace

from crate_digger.db.judgements import MISSING
from crate_digger.discovery.search_evidence import evidence
from crate_digger.discovery.search_plan import choose_searches, search_candidates
from crate_digger.judging.questions import SEARCH_TARGET


def requests_for(taste, cards, candidates):
    groups = defaultdict(list)
    for row in candidates:
        groups[row["batch"]].append(row["person_id"])
    batches = []
    for group in sorted(groups):
        ids = sorted(groups[group])
        text = taste + "\n\nPerson evidence:\n" + "\n".join(cards[p] for p in ids)
        questions = [
            replace(
                SEARCH_TARGET,
                name=f"search_target_{p}",
                instructions=SEARCH_TARGET.instructions + f" Assess only person_id {p}; score "
                "independently using the shared rubric, not relative rank.",
            )
            for p in ids
        ]
        batches.append((ids, text, questions))
    return batches


def valid(value):
    return isinstance(value, int | float) and math.isfinite(value) and 0 <= value <= 1


def plan(db, conn, config, settings, limit, source, judge=None, *, refresh=False, at=None):
    candidates = search_candidates(conn, config, settings, source, at)
    if not candidates:
        return {
            "plan": [],
            "selection": {
                "method": "deterministic",
                "population": 0,
                "cache_coverage": 0,
                "fallback_reason": "No people due.",
            },
        }
    values = {r["person_id"]: None for r in candidates}
    hashes = {}
    batches = []
    if judge is not None:
        taste, cards = evidence(conn, settings, source, list(values))
        batches = requests_for(taste, cards, candidates)
        for ids, text, questions in batches:
            for p, q in zip(ids, questions, strict=True):
                key = judge.input_hash(q, text)
                hashes[p] = key
                answer = db.judgements.get(conn, key)
                values[p] = None if answer is MISSING else answer
    before = sum(valid(v) for v in values.values())
    # Reads never consult credentials or call ask(). One shared Judge stops requests after
    # unavailability across sources. Batches include only eligible, non-blocked people.
    enabled = settings.judge_enabled is not False
    available = True
    if refresh and enabled and judge is not None and not judge.unavailable:
        try:
            available = judge.available
        except OSError:
            available = False
            judge.unavailable = "The configured judge credentials could not be read."
    if refresh and enabled and judge is not None and not judge.unavailable and available:
        if judge.progress:
            judge.progress(
                "search_targets_judging",
                {"source": source, "count": len(values), "batches": len(batches)},
            )
        answers = judge.ask_many([(None, text, qs) for _, text, qs in batches])
        for (ids, _, questions), answer in zip(batches, answers, strict=True):
            for p, q in zip(ids, questions, strict=True):
                values[p] = answer.get(q.name)
    covered = sum(valid(v) for v in values.values())
    complete = covered == len(values)
    use_judged = enabled and judge is not None and complete
    reason = None
    if not use_judged:
        reason = (
            "Judging is disabled."
            if not enabled
            else "Judge unavailable; using collection support and explicit preferences."
            if judge is None or judge.unavailable or not available
            else "Cached assessments are incomplete or outdated; using collection support "
            "and explicit preferences."
        )
    rows = choose_searches(candidates, settings, limit, values if use_judged else None)
    for row in rows:
        row["method"] = "judged" if use_judged else "deterministic"
        row["input_hash"] = hashes.get(row["person_id"])
        if not use_judged:
            row["judgement"] = None
            row["reason"] += " Provisional collection-backed order (fallback)."
    return {
        "plan": rows,
        "selection": {
            "method": "judged" if use_judged else "deterministic",
            "fallback_reason": reason,
            "population": len(values),
            "cache_coverage": covered,
            "cached_before": before,
            "unknown": len(values) - covered,
            "batches": len(batches),
            "max_batch_size": 50,
            "scale": "0–4 rubric levels plus one DJ adjustment",
            "population_hash": hashlib.sha256(json.dumps(sorted(values)).encode()).hexdigest(),
        },
    }

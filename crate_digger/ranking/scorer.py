"""Scoring, the review queue, score breakdowns and learning weights from reviews."""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from crate_digger.db import Database, assessments
from crate_digger.db.affinities import all_adjustments
from crate_digger.db.settings import TasteSettings
from crate_digger.discovery.source import Signal
from crate_digger.judging.judge import Judge
from crate_digger.judging.questions import (
    FIT,
    Question,
    intent_question,
)
from crate_digger.ranking import artists, feedback, policy
from crate_digger.ranking import taste as activity_taste
from crate_digger.ranking.cards import ASSESSMENT_VERSION, assessment_card, taste_card
from crate_digger.ranking.corpus import CODE_FEATURES, Corpus
from crate_digger.text.timeutil import now


def priors(signals: Sequence[Signal] = ()) -> dict[str, float]:
    """Neutral code/popularity weights, other signals' priors, and fit from the owner's card.

    Popularity is a separate explicit preference. Order is the learned feature order.
    """
    return (
        {
            signal.feature: 0.0 if signal.feature.startswith("popularity") else signal.prior
            for signal in signals
        }
        | {name: 0.0 for name in CODE_FEATURES}
        | {"fit": 1.0}
    )


MODEL_KEY = "model"
ORDER_ONLY = frozenset({"freshness", "intent"})


def model_semantics(settings: TasteSettings) -> str:
    semantics = (
        f"{activity_taste.semantic_version(settings)}:{policy.VERSION}:"
        f"{settings.dismissed_weight}:{ASSESSMENT_VERSION}"
    )
    return f"{semantics}:{feedback.VERSION}" if settings.taste_model == "activity" else semantics


@dataclass
class Model:
    semantics: str = "legacy"
    bias: float = 0.0
    weights: dict[str, float] = field(default_factory=lambda: priors())
    version: int = 0
    trained_at: str | None = None
    labels: dict[str, int] = field(default_factory=dict)
    status: str = "neutral"
    scales: dict[str, float] = field(default_factory=dict)
    validation: dict = field(default_factory=dict)

    @classmethod
    def load(
        cls, conn: sqlite3.Connection, db: Database, start: dict[str, float] | None = None
    ) -> Model:
        start = start if start is not None else priors()
        stored = db.settings.get(conn, MODEL_KEY)
        semantics = model_semantics(db.settings.taste(conn))
        if not stored or stored.get("semantics", "legacy") != semantics:
            return cls(
                weights=dict(start),
                semantics=semantics,
                version=stored.get("version", 0) if stored else 0,
            )
        stored["weights"] = dict(start) | stored.get("weights", {})
        return cls(**stored)

    def as_dict(self) -> dict:
        return {
            "semantics": self.semantics,
            "bias": self.bias,
            "weights": self.weights,
            "version": self.version,
            "trained_at": self.trained_at,
            "labels": self.labels,
            "status": self.status,
            "scales": self.scales,
            "validation": self.validation,
        }

    def popularity(self) -> dict[str, str]:
        """Direction of each popularity feature's learned weight."""
        return {
            name: "neutral" if abs(weight) < 0.05 else ("positive" if weight > 0 else "negative")
            for name, weight in self.weights.items()
            if name.startswith("popularity")
        }


def fit_feature(fit: float | None) -> float:
    """Clipped-logit fit feature; model estimates are not calibrated owner-like probabilities."""
    if fit is None:
        return 0.0
    clipped = min(max(fit, 0.02), 0.98)
    return math.log(clipped / (1 - clipped))


def learned_vector(
    values: dict[str, float | None], features: Sequence[str], scales: dict[str, float]
) -> list[float]:
    """Bound code features to [0, 1] in frozen population units; preserve raw fit log-odds."""
    return [
        *(
            min(1.0, max(0.0, float(values[name] or 0.0) / scales.get(name, 1.0)))
            for name in features
        ),
        fit_feature(values.get("fit")),
    ]


@dataclass
class Scored:
    track_id: int
    artist: str
    title: str
    score: float
    contributions: dict[str, float]
    excluded: str | None = None
    exploration: bool = False
    values: dict[str, float | None] = field(default_factory=dict)
    recommendation_score: float | None = None

    @property
    def recommended(self) -> bool | None:
        if self.excluded:
            return False
        if self.recommendation_score is None:
            return None
        return self.recommendation_score > 0

    def as_dict(self) -> dict:
        return {
            "track_id": self.track_id,
            "model_fit": self.values.get("fit"),
            "artist": self.artist,
            "title": self.title,
            "score": self.score,
            "recommendation_score": self.recommendation_score,
            "recommended": self.recommended,
            "contributions": self.contributions,
            "excluded": self.excluded,
            "exploration": self.exploration,
        }


class Ranker:
    """Combines facts, judgements and weights. Build one per operation."""

    def __init__(
        self,
        db: Database,
        judge: Judge | None = None,
        today: date | None = None,
        signals: Sequence[Signal] = (),
        providers: dict[str, str] | None = None,
    ):
        self.db = db
        self.priors = priors(signals)
        self.bounded_context = True
        self._prepared_context = None
        self.current_fit_ids = set()
        self._using_retained = set()
        self._receipt_contexts = {}
        self._taste_hashes = {}
        self.checkpoint = None
        with db.connect() as conn:
            self.settings: TasteSettings = db.settings.taste(conn)
            self.corpus = Corpus(conn, self.settings, today, signals, providers)
            self.model = Model.load(conn, db, self.priors)
            self._activity_snapshot = activity_taste.load(conn)
            self._artist_snapshot = artists.load(conn)
            snapshot = (
                self._artist_snapshot
                if self.settings.taste_model == "artist"
                else self._activity_snapshot
            )
            self.assessment_members = {
                m for r in (snapshot or {}).get("recordings", []) for m in r["members"]
            }
            self._artist_adjustments = all_adjustments(conn)
            self._refresh_summary = db.settings.get(conn, "assessment_refresh_summary")
            self._refresh_retry_ids = {
                self.corpus.identity.representative.get(tid, tid)
                for tid in db.settings.get(conn, "assessment_refresh_retry", [])
            }
            self._retained = {}
            if judge:
                for row in assessments.load(conn, self.settings.taste_model, judge.backend.model):
                    tid = self.corpus.identity.representative.get(row["track_id"])
                    if tid is not None:
                        old = self._retained.get(tid)
                        if old is None or row["assessed_at"] > old["assessed_at"]:
                            self._retained[tid] = row
            self.feedback = (
                feedback.LocalFeedback(
                    self.corpus, self.assessment_snapshot, self._artist_adjustments
                )
                if self.settings.taste_model == "activity"
                else None
            )
            self._base_taste = taste_card(conn, self.corpus)
            self._taste_review_ids = {
                member
                for row in conn.execute("SELECT track_id FROM taste_reviews")
                for member in self.corpus.identity.members(row[0])
            }
        self.learned: tuple[str, ...] = (*self.corpus.feature_names, "fit")
        self.popularity_scales = policy.scales(
            [self.corpus.features(t) for t in self.corpus.identity.groups],
            [name for name in self.corpus.feature_names if name.startswith("popularity")],
        )
        enabled = self.settings.judge_enabled
        if enabled is None:
            enabled = judge is not None and (judge.offline or judge.available)
        self.judge = judge if enabled else None
        if (
            self.settings.taste_model == "activity"
            and self.judge
            and not self.judge.offline
            and self.judge.persist
        ):
            from crate_digger.ranking.refresh import save_exact

            self.checkpoint = lambda ids: save_exact(self, ids)

    @property
    def assessment_snapshot(self):
        if self.settings.taste_model == "artist":
            if not self.bounded_context:
                return self._artist_snapshot
            from crate_digger.ranking.context import prepare

            if self._prepared_context is None:
                self._prepared_context = prepare(
                    self._artist_snapshot,
                    self.settings,
                    lambda selected: artists.shared(selected, self._artist_adjustments),
                )
            return self._prepared_context[0]
        if not self.bounded_context:
            return self._activity_snapshot
        if self._prepared_context is None:
            self._prepared_context = activity_taste.prepare(self._activity_snapshot, self.settings)
        return self._prepared_context[0]

    def taste(self, exclude_track_id: int | None):
        if self.settings.taste_model == "artist":
            excluded = self.corpus.identity.members(exclude_track_id) if exclude_track_id else ()
            if self.bounded_context:
                if not excluded:
                    _ = self.assessment_snapshot
                    if self._prepared_context is None:
                        raise RuntimeError("Assessment context was not prepared")
                    return self._prepared_context[1]
                from crate_digger.ranking.context import prepare

                return prepare(
                    self._artist_snapshot,
                    self.settings,
                    lambda selected: artists.shared(selected, self._artist_adjustments),
                    excluded,
                )[1]
            return artists.shared(self._artist_snapshot, self._artist_adjustments, excluded)
        if self.settings.taste_model == "activity":
            excluded = self.corpus.identity.members(exclude_track_id) if exclude_track_id else ()
            if self.bounded_context and not excluded:
                _ = self.assessment_snapshot
                if self._prepared_context is None:
                    raise RuntimeError("Assessment context was not prepared")
                return self._prepared_context[1]
            return activity_taste.card(
                self._activity_snapshot, self.settings, excluded, bounded=self.bounded_context
            )
        if exclude_track_id is None or exclude_track_id not in self._taste_review_ids:
            text = self._base_taste
        else:
            with self.db.connect() as conn:
                text = taste_card(conn, self.corpus, exclude_track_id)
        if self.bounded_context and len(text.encode()) > self.settings.context_max_bytes:
            raise ValueError("Taste directions exceed the shared context byte budget.")
        return text

    def judgements(
        self, track_ids: list[int], judge: Judge | None = None, *, scope: str = "candidates"
    ) -> dict[int, dict[str, float | None]]:
        """Fit answers from taste and track evidence."""
        judge = judge or self.judge
        if not judge or not track_ids:
            return {track_id: {} for track_id in track_ids}
        if self.settings.taste_model in ("activity", "artist"):
            if self.settings.taste_model == "artist" and self._artist_snapshot is None:
                return {track_id: {} for track_id in track_ids}
            current = {
                tid: {"fit": self._retained[tid]["value"]}
                for tid in track_ids
                if scope != "reviews" and self._receipt_current(tid, judge)
            }
            remaining = [tid for tid in track_ids if tid not in current]
            if remaining:
                current.update(self._batched_judgements(remaining, judge, scope))
            return self._reuse(track_ids, current, scope)
        checkpoint = self.checkpoint
        requests: list[tuple[int, str, list[Question]]] = []
        for track_id in track_ids:
            evidence = assessment_card(
                self.corpus, track_id, complete=self.settings.taste_model == "activity"
            )
            if evidence is None:
                continue
            questions = [FIT]
            requests.append((track_id, f"{self.taste(track_id)}\n\n{evidence}", questions))
        results: dict[int, dict[str, float | None]] = {track_id: {} for track_id in track_ids}
        for (track_id, _, _), answers in zip(
            requests,
            judge.ask_many(
                requests,
                scope=scope,
                on_result=(lambda index, _: checkpoint([requests[index][0]]))
                if checkpoint
                else None,
            ),
            strict=True,
        ):
            results[track_id] |= answers
        return self._reuse(track_ids, results, scope)

    def _reuse(self, ids, results, scope):
        if scope == "reviews":
            return results
        for tid in ids:
            if results[tid].get("fit") is not None:
                self.current_fit_ids.add(tid)
                self._using_retained.discard(tid)
            elif tid in self._retained:
                results[tid]["fit"] = self._retained[tid]["value"]
                self._using_retained.add(tid)
        return results

    def _feedback_context(self, track_id):
        if track_id in self._using_retained:
            row = self._retained[track_id]
            if row["context_id"] not in self._receipt_contexts:
                self._receipt_contexts[row["context_id"]] = json.loads(row["baseline"])
            return row["context_id"], self._receipt_contexts[row["context_id"]]
        return None

    def _receipt_current(self, track_id, judge):
        from crate_digger.ranking.requests import CANDIDATE_INPUT_FORMAT, candidate_question, digest

        row = self._retained.get(track_id)
        if (
            self.settings.taste_model != "activity"
            or row is None
            or row["model"] != judge.backend.model
        ):
            return False
        if row["context_id"] not in self._receipt_contexts:
            self._receipt_contexts[row["context_id"]] = json.loads(row["baseline"])
        context = self._receipt_contexts[row["context_id"]].get("request_context", {})
        if context.get("format") != CANDIDATE_INPUT_FORMAT:
            return False
        excluded = (
            track_id
            if self.assessment_members.intersection(self.corpus.identity.members(track_id))
            else None
        )
        if excluded not in self._taste_hashes:
            self._taste_hashes[excluded] = digest(self.taste(excluded))
        return (
            context["taste"] == self._taste_hashes[excluded]
            and context["facts"].get(str(track_id))
            == digest(assessment_card(self.corpus, track_id, complete=True) or "")
            and context["questions"].get(str(track_id))
            == judge.input_hash(candidate_question(track_id), "")
        )

    def _batched_judgements(self, track_ids, judge, scope="candidates"):
        from crate_digger.ranking.requests import fit_requests

        checkpoint = self.checkpoint
        plans = list(fit_requests(self, track_ids))
        results = {t: {} for t in track_ids}
        requests = [(None, text, questions) for _, text, questions in plans]
        # Warm the shared input once before concurrent requests can all write a cold cache.
        # Questions remain independent and every candidate is still assessed.
        weights = [len(targets) for targets, _, _ in plans]
        total = sum(weights)
        answers = judge.ask_many(
            requests[:1],
            weights=weights[:1],
            total=total,
            scope=scope,
            on_result=(lambda index, _: checkpoint(plans[index][0]))
            if checkpoint and scope != "reviews"
            else None,
        )
        if requests[1:]:
            answers += judge.ask_many(
                requests[1:],
                weights=weights[1:],
                offset=weights[0],
                total=total,
                scope=scope,
                on_result=(lambda index, _: checkpoint(plans[index + 1][0]))
                if checkpoint and scope != "reviews"
                else None,
            )
        for (targets, _, _), batch in zip(plans, answers, strict=True):
            for t in targets:
                results[t] = {"fit": batch.get(f"fit_{t}")}
        return results

    def score(self, track_id: int, judged: dict[str, float | None] | None = None) -> Scored:
        judged = judged or {}
        values: dict[str, float | None] = dict(self.corpus.features(track_id))
        values["fit"] = judged.get("fit")
        contributions = {"baseline": self.model.bias}
        vector = learned_vector(values, self.corpus.feature_names, self.model.scales)
        for name, value in zip(self.learned, vector, strict=True):
            if not name.startswith("popularity"):
                contributions[name] = self.model.weights.get(name, 0.0) * value
        popularity = [
            min(1.0, max(0.0, observed / scale))
            for name, scale in self.popularity_scales.items()
            if (observed := values[name]) is not None
        ]
        values["popularity"] = max(popularity) if popularity else None
        contributions["popularity_preference"] = self.settings.popularity_preference * (
            values["popularity"] or 0.0
        )
        blocked, _, matches = self.corpus.producer(track_id)
        contributions["producer_preferences"] = self.corpus.production_preference(
            track_id, "producer"
        )[1]
        contributions["remixer_preferences"] = self.corpus.production_preference(
            track_id, "remixer"
        )[1]
        contributions["dj_preferences"] = self.corpus.dj(track_id)[0]
        if self.settings.taste_model == "artist":
            # Affinities enter fit once. Legacy offsets are preserved but dormant here.
            for name in ("producer_preferences", "remixer_preferences", "dj_preferences"):
                contributions[name] = 0.0
        if self.feedback:
            for role in ("producer", "remixer"):
                matches_for_role = self.corpus.production_preference(track_id, role)[2]
                contributions[f"{role}_preferences"] = self.feedback.legacy_adjustment(
                    matches_for_role, role
                )
            contributions["dj_preferences"] = self.feedback.legacy_adjustment(
                self.corpus.dj(track_id)[1], "dj"
            )
            contributions.update(
                self.feedback.contributions(track_id, self._feedback_context(track_id))
            )
        age = self.corpus.days_since_seen(track_id)
        values["days_since_seen"] = age
        if age is not None:
            half_life = self.settings.freshness_half_life_days
            contributions["freshness"] = (
                self.settings.freshness_weight * 0.5 ** (age / half_life) if half_life else 0.0
            )
        excluded = None
        owned_id = self.corpus.collection_matches.get(track_id)
        if self.corpus.tracks[track_id]["owned"] or owned_id is not None:
            excluded = f"already in collection: track {owned_id or track_id}"
        elif blocked:
            names = ", ".join(m["name"] for m in matches if m["preference"] == "block")
            excluded = f"producer blocked: {names}"
        intent_value = judged.get("intent")
        if intent_value is not None:
            values["intent"] = intent_value
            contributions["intent"] = self.settings.intent_weight * (2 * intent_value - 1)
        contributions = {
            name: round(float(value), 4) + 0.0 for name, value in contributions.items()
        }
        track = self.corpus.tracks[track_id]
        recommendation_score = (
            round(sum(v for k, v in contributions.items() if k not in ORDER_ONLY), 4)
            if values["fit"] is not None
            else None
        )
        return Scored(
            track_id=track_id,
            artist=track["artist"],
            title=track["title"],
            score=round(sum(contributions.values()), 4),
            contributions=contributions,
            excluded=excluded,
            values=values,
            recommendation_score=recommendation_score,
        )

    def queue(
        self,
        limit: int | None = None,
        intent: str | None = None,
        *,
        offset: int = 0,
        search: str = "",
    ) -> dict:
        """One current ranking; limits only page it, never change its membership or order."""
        if (limit is not None and limit < 1) or offset < 0:
            raise ValueError("limit must be positive and offset must be non-negative")
        notes: list[str] = []
        if self.corpus.review_conflicts:
            notes.append(
                "Conflicting reviews on equivalent tracks are excluded from learning; run identity repair --dry-run for details."
            )
        intent_spend: dict | None = None
        stage = [self.score(track_id) for track_id in self.corpus.candidates()]
        excluded = [item for item in stage if item.excluded]
        eligible = [item for item in stage if not item.excluded]
        if self.judge:
            judged = self.judgements([item.track_id for item in eligible])
            if intent:
                intent_spend = self._judge_intent(self.judge, intent, eligible, judged, notes)
            rescored = [self.score(item.track_id, judged[item.track_id]) for item in eligible]
            excluded += [item for item in rescored if item.excluded]
            eligible = [item for item in rescored if not item.excluded]
        elif intent:
            notes.append("intent ignored: the judge is disabled")
        fit_coverage = {
            "eligible": len(eligible),
            "known": sum(item.values.get("fit") is not None for item in eligible),
            "unknown": sum(item.values.get("fit") is None for item in eligible),
        }
        assessed = [
            item
            for item in eligible
            if item.recommendation_score is not None
            and (not intent or item.values.get("intent") is not None)
        ]
        withheld = len(eligible) - len(assessed)
        recommended = [item for item in assessed if item.recommended]
        assessment = {
            "status": ("partial" if assessed else "blocked")
            if withheld
            else ("ready" if assessed else "empty"),
            "eligible": len(eligible),
            "ready": len(assessed),
            "recommended": len(recommended),
            "not_recommended": len(assessed) - len(recommended),
            "withheld": withheld,
            "current": sum(item.track_id not in self._using_retained for item in assessed),
            "retained": sum(item.track_id in self._using_retained for item in assessed),
            "judge_enabled": bool(self.judge),
        }
        if withheld:
            notes.append(f"{withheld} tracks withheld: no usable assessment is available.")
        if assessment["retained"]:
            notes.append(
                f"{assessment['retained']} tracks use earlier assessments; new tracks and the top {self.settings.assessment_refresh_limit} are refreshed each dig."
            )
        if self._refresh_summary is not None:
            assessment["refresh"] = self._refresh_summary
            assessment["deferred"] = sum(
                item.values.get("fit") is None and item.track_id not in self._refresh_retry_ids
                for item in eligible
            )
        ranked = sorted(recommended, key=lambda s: (-s.score, s.track_id))
        if query := search.strip().casefold():
            ranked = [item for item in ranked if query in f"{item.artist} {item.title}".casefold()]
        items = []
        end = offset + limit if limit is not None else None
        for rank, item in enumerate(ranked[offset:end], start=offset + 1):
            entry = item.as_dict() | {"rank": rank}
            if item.track_id in self._retained:
                receipt = self._retained[item.track_id]
                entry["assessment"] = {
                    "status": "retained" if item.track_id in self._using_retained else "current",
                    "context_id": receipt["context_id"],
                    "assessed_at": receipt["assessed_at"],
                }
            entry["links"] = self.corpus.links(item.track_id)
            entry["facts"] = self._summary(item.track_id)
            items.append(entry)
        spend = self.judge.spend() if self.judge else None
        if spend is not None and intent_spend is not None:
            for key in (
                "requests",
                "input_tokens",
                "errors",
                "ordinary_tokens",
                "cached_tokens",
                "cache_write_tokens",
                "cache_write_30m_tokens",
                "cache_write_12h_tokens",
                "usd_exact",
            ):
                spend[key] = spend.get(key, 0) + intent_spend.get(key, 0)
            spend["usd"] = round(spend["usd_exact"], 4)
            spend["first_error"] = spend["first_error"] or intent_spend["first_error"]
            spend["unavailable"] = spend["unavailable"] or intent_spend["unavailable"]
        return {
            "items": items,
            "total": len(ranked),
            "offset": offset,
            "limit": limit,
            "candidates": len(stage),
            "excluded": len(excluded),
            "exploration": 0,
            "model_version": self.model.version,
            "taste_model": self.settings.taste_model,
            "taste_coverage": artists.profile(self._artist_snapshot, self._artist_adjustments)[
                "coverage"
            ]
            if self.settings.taste_model == "artist"
            else activity_taste.profile(self._activity_snapshot, self.settings).get("coverage")
            if self.settings.taste_model == "activity"
            else None,
            "judge": bool(self.judge),
            "fit_coverage": fit_coverage,
            "assessment": assessment,
            "notes": notes,
            "spend": spend,
        }

    def _summary(self, track_id: int) -> dict:
        facts = self.corpus.facts(track_id, limit=5)
        return {
            key: facts[key]
            for key in (
                "sets",
                "signals",
                "djs",
                "dj_people",
                "credits",
                "events",
                "latest_set",
                "latest_sets",
                "co_played_owned",
                "last_seen",
                "links",
            )
        }

    def breakdown(self, track_id: int) -> dict:
        if track_id not in self.corpus.tracks:
            raise KeyError(f"No track {track_id}")
        judged = self.judgements([track_id])[track_id]
        scored = self.score(track_id, judged)
        return scored.as_dict() | {
            "values": scored.values,
            "local_feedback": self.feedback.detail(track_id, self._feedback_context(track_id))
            if self.feedback
            else None,
            "assessment": {
                "status": "retained" if track_id in self._using_retained else "current",
                "assessed_at": self._retained[track_id]["assessed_at"],
                "context_id": self._retained[track_id]["context_id"],
            }
            if track_id in self._retained
            else None,
            "artist_evidence": artists.profile(
                self._artist_snapshot,
                self._artist_adjustments,
                self.corpus.identity.members(track_id),
            )
            if self.settings.taste_model == "artist"
            else None,
            "facts": self.corpus.facts(track_id),
            "related_tracks": self.corpus.related_tracks(track_id),
            "appearances": self.corpus.appearances(track_id),
            "review": self.corpus.reviews.get(track_id),
            "owned": self.corpus.owned(track_id),
            "date_added": self.corpus.date_added(track_id),
            "stored_owned": bool(self.corpus.tracks[track_id]["owned"]),
            "identity": self.corpus.identity.describe(track_id),
            "review_conflicts": self.corpus.review_conflicts,
            "model_version": self.model.version,
            "taste_model": self.settings.taste_model,
            "taste_coverage": artists.profile(self._artist_snapshot, self._artist_adjustments)[
                "coverage"
            ]
            if self.settings.taste_model == "artist"
            else activity_taste.profile(self._activity_snapshot, self.settings).get("coverage")
            if self.settings.taste_model == "activity"
            else None,
        }

    def labelled(self) -> list[tuple[int, float, float]]:
        """(track_id, label, sample weight), bounded for explicit paid training."""
        weights = {
            "up": (1.0, 1.0),
            "down": (0.0, 1.0),
            "dismiss": (0.0, self.settings.dismissed_weight),
        }
        rows = [
            (track_id, *weights[verdict])
            for track_id, verdict in sorted(self.corpus.review_labels.items())
            if track_id in self.corpus.tracks
        ]
        if len(rows) <= self.settings.context_review_examples:
            return rows
        # Paid training is an explicit operation, using a bounded, class-balanced sample.
        from crate_digger.ranking.context import balanced_reviews

        with self.db.connect() as conn:
            dates = {
                self.corpus.identity.representative[r["track_id"]]: r["reviewed_at"]
                for r in conn.execute("SELECT * FROM reviews ORDER BY reviewed_at, track_id")
            }
        examples = [
            {
                "track_id": tid,
                "review": self.corpus.review_labels[tid],
                "reviewed_at": dates.get(tid),
            }
            for tid, _, _ in rows
        ]
        selected = balanced_reviews(examples, self.settings.context_review_examples)
        selected += sorted(
            [r for r in examples if r["review"] == "dismiss"],
            key=lambda r: (r["reviewed_at"] or "", r["track_id"]),
            reverse=True,
        )[: self.settings.context_review_examples - len(selected)]
        ids = {r["track_id"] for r in selected}
        return [row for row in rows if row[0] in ids]

    def train(self) -> dict:
        """Promote constrained weights only when held-out explicit reviews support them."""
        labelled = self.labelled()
        counts = {
            verdict: sum(1 for t, _, _ in labelled if self.corpus.reviews[t] == verdict)
            for verdict in ("up", "down", "dismiss")
        }
        model = Model(
            semantics=model_semantics(self.settings),
            weights=dict(self.priors),
            version=self.model.version + 1,
            trained_at=now(),
            labels=counts,
        )
        enough = min(counts["up"], counts["down"]) >= policy.MIN_EACH_CLASS
        judged = self.judgements([t for t, _, _ in labelled], scope="reviews") if enough else {}
        model.scales = self.learning_scales()
        model.validation = self.validate_learning(judged, model.scales)
        if model.validation["accepted"]:
            candidate = model.validation["candidate"]
            model.bias = candidate["bias"]
            model.weights = dict(zip(self.learned, candidate["weights"], strict=True))
            model.status = "trained"
        with self.db.connect() as conn:
            self.db.settings.put(conn, MODEL_KEY, model.as_dict())
        self.model = model
        return model.as_dict() | {"popularity": model.popularity()}

    def learning_scales(self) -> dict[str, float]:
        return policy.scales(
            [self.corpus.features(t) for t in self.corpus.identity.groups],
            self.corpus.feature_names,
        )

    def learning_rows(self, labelled, judged, scales):
        rows, offsets = [], []
        for t, _, _ in labelled:
            answers = judged.get(t, {})
            rows.append(
                learned_vector(
                    self.corpus.features(t) | {"fit": answers.get("fit")},
                    self.corpus.feature_names,
                    scales,
                )
            )
            # Learn acceptance from taste adjustments; freshness and intent only order picks.
            scored = self.score(t, answers)
            offsets.append(
                sum(
                    v
                    for k, v in scored.contributions.items()
                    if k != "baseline" and k not in self.learned and k not in ORDER_ONLY
                )
            )
        return rows, offsets

    def validate_learning(self, judged, scales=None) -> dict:
        labelled = self.labelled()
        rows, offsets = self.learning_rows(
            labelled, judged, scales if scales is not None else self.learning_scales()
        )
        requires_fit = self.judge is not None or self.settings.judge_enabled is True
        result = policy.assess(
            rows,
            [y for _, y, _ in labelled],
            [w for _, _, w in labelled],
            offsets,
            [self.corpus.review_labels[t] != "dismiss" for t, _, _ in labelled],
            [self.priors[name] for name in self.learned],
            policy.bounds(self.learned),
            coverage=not requires_fit
            or all(judged.get(t, {}).get("fit") is not None for t, _, _ in labelled),
        )
        for prediction in result.get("predictions", []):
            prediction["track_id"] = labelled[prediction.pop("row")][0]
        return result

    def _judge_intent(self, judge: Judge, intent, eligible, judged, notes):
        intent_judge = Judge(
            self.db,
            judge.backend,
            offline=judge.offline,
            persist=judge.persist,
            workers=judge.workers,
            progress=judge.progress,
        )
        question = intent_question(intent)
        requests = [
            (item.track_id, evidence, [question])
            for item in eligible
            if (evidence := assessment_card(self.corpus, item.track_id))
        ]
        answered = 0
        for (track_id, _, _), answers in zip(
            requests, intent_judge.ask_many(requests), strict=True
        ):
            judged[track_id] |= answers
            answered += answers.get("intent") is not None
        intent_spend = intent_judge.spend()
        if answered == len(requests):
            notes.append(f"intent scored {answered} tracks; no crate saved")
        else:
            notes.append(
                f"intent scored {answered} of {len(requests)} tracks; "
                f"{len(requests) - answered} received no intent answer; no crate saved"
            )
        return intent_spend

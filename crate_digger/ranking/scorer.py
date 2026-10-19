"""Scoring, the review queue, score breakdowns and learning weights from reviews."""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from crate_digger.db import Database
from crate_digger.db.settings import TasteSettings
from crate_digger.db.traits import Trait
from crate_digger.discovery.source import Signal
from crate_digger.judging.judge import Judge
from crate_digger.judging.questions import (
    FIT,
    Question,
    intent_question,
    trait_question,
)
from crate_digger.ranking import taste as activity_taste
from crate_digger.ranking.cards import evidence_card, taste_card
from crate_digger.ranking.corpus import CODE_FEATURES, Corpus
from crate_digger.ranking.learn import fit_logistic, sigmoid
from crate_digger.text.timeutil import now


def priors(signals: Sequence[Signal] = ()) -> dict[str, float]:
    """Starting weights: each source signal at its declared prior, code features neutral, and
    fit trusted because it reads the owner's own card. Order is the learned feature order."""
    return (
        {signal.feature: signal.prior for signal in signals}
        | {name: 0.0 for name in CODE_FEATURES}
        | {"fit": 1.0}
    )


L2 = 1.0
MIN_EACH_CLASS = 3
MODEL_KEY = "model"
# Which slot each track held in the last queue shown, so reviews can record it.
LAST_QUEUE_KEY = "last_queue"


@dataclass
class Model:
    semantics: str = "legacy"
    bias: float = 0.0
    weights: dict[str, float] = field(default_factory=lambda: priors())
    version: int = 0
    trained_at: str | None = None
    labels: dict[str, int] = field(default_factory=dict)
    status: str = "neutral"
    trait_suggestions: dict[str, float] = field(default_factory=dict)

    @classmethod
    def load(
        cls, conn: sqlite3.Connection, db: Database, start: dict[str, float] | None = None
    ) -> Model:
        start = start if start is not None else priors()
        stored = db.settings.get(conn, MODEL_KEY)
        semantics = activity_taste.semantic_version(db.settings.taste(conn))
        if not stored or stored.get("semantics", "legacy") != semantics:
            return cls(weights=dict(start), semantics=semantics)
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
            "trait_suggestions": self.trait_suggestions,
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


def learned_vector(values: dict[str, float | None], features: Sequence[str]) -> list[float]:
    """Values for the learned weights (features, then fit); missing values are neutral (0)."""
    return [*(float(values[name] or 0.0) for name in features), fit_feature(values.get("fit"))]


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

    def as_dict(self) -> dict:
        return {
            "track_id": self.track_id,
            "artist": self.artist,
            "title": self.title,
            "score": self.score,
            "probability": round(sigmoid(self.score), 4),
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
        with db.connect() as conn:
            self.settings: TasteSettings = db.settings.taste(conn)
            self.corpus = Corpus(conn, self.settings, today, signals, providers)
            self.model = Model.load(conn, db, self.priors)
            self.traits: list[Trait] = db.traits.all(conn)
            self._activity_snapshot = activity_taste.load(conn)
            self._base_taste = taste_card(conn, self.corpus)
            self._taste_review_ids = {
                member
                for row in conn.execute("SELECT track_id FROM taste_reviews")
                for member in self.corpus.identity.members(row[0])
            }
        self.learned = (*self.corpus.feature_names, "fit")
        enabled = self.settings.judge_enabled
        if enabled is None:
            enabled = judge is not None and judge.available
        self.judge = judge if enabled else None

    def taste(self, exclude_track_id: int | None) -> str:
        if self.settings.taste_model == "activity":
            excluded = self.corpus.identity.members(exclude_track_id) if exclude_track_id else ()
            return activity_taste.card(self._activity_snapshot, self.settings, excluded)
        if exclude_track_id is None or exclude_track_id not in self._taste_review_ids:
            return self._base_taste
        with self.db.connect() as conn:
            return taste_card(conn, self.corpus, exclude_track_id)

    def judgements(
        self, track_ids: list[int], judge: Judge | None = None
    ) -> dict[int, dict[str, float | None]]:
        """Fit (taste + evidence) and trait (evidence only) answers per track."""
        judge = judge or self.judge
        if not judge or not track_ids:
            return {track_id: {} for track_id in track_ids}
        if self.settings.taste_model == "activity":
            return self._activity_judgements(track_ids, judge)
        trait_questions = [trait_question(trait.name, trait.question) for trait in self.traits]
        requests: list[tuple[int, str, list[Question]]] = []
        for track_id in track_ids:
            evidence = evidence_card(
                self.corpus, track_id, complete=self.settings.taste_model == "activity"
            )
            if evidence is None:
                continue
            questions = [FIT]
            requests.append((track_id, f"{self.taste(track_id)}\n\n{evidence}", questions))
            if trait_questions:
                requests.append((track_id, evidence, trait_questions))
        results: dict[int, dict[str, float | None]] = {track_id: {} for track_id in track_ids}
        for (track_id, _, _), answers in zip(requests, judge.ask_many(requests), strict=True):
            results[track_id] |= answers
        return results

    def _activity_judgements(self, track_ids, judge):
        from crate_digger.ranking.requests import fit_requests

        plans = list(fit_requests(self, track_ids))
        results = {t: {} for t in track_ids}
        answers = judge.ask_many([(None, text, questions) for _, text, questions in plans])
        for (targets, _, _), batch in zip(plans, answers, strict=True):
            for t in targets:
                results[t] = {"fit": batch.get(f"fit_{t}")}
        trait_questions = [trait_question(t.name, t.question) for t in self.traits]
        if trait_questions:
            requests = [
                (t, evidence_card(self.corpus, t, complete=True), trait_questions)
                for t in track_ids
            ]
            requests = [r for r in requests if r[1] is not None]
            for (t, _, _), answer in zip(requests, judge.ask_many(requests), strict=True):
                results[t] |= answer
        return results

    def score(self, track_id: int, judged: dict[str, float | None] | None = None) -> Scored:
        judged = judged or {}
        values: dict[str, float | None] = dict(self.corpus.features(track_id))
        values["fit"] = judged.get("fit")
        contributions = {"baseline": self.model.bias}
        vector = learned_vector(values, self.corpus.feature_names)
        for name, value in zip(self.learned, vector, strict=True):
            contributions[name] = self.model.weights.get(name, 0.0) * value
        blocked, _, matches = self.corpus.producer(track_id)
        contributions["producer_preferences"] = self.corpus.production_preference(
            track_id, "producer"
        )[1]
        contributions["remixer_preferences"] = self.corpus.production_preference(
            track_id, "remixer"
        )[1]
        contributions["dj_preferences"] = self.corpus.dj(track_id)[0]
        age = self.corpus.days_since_seen(track_id)
        values["days_since_seen"] = age
        if age is not None:
            half_life = self.settings.freshness_half_life_days
            contributions["freshness"] = self.settings.freshness_weight * 0.5 ** (age / half_life)
        excluded = None
        owned_id = self.corpus.collection_matches.get(track_id)
        if self.corpus.tracks[track_id]["owned"] or owned_id is not None:
            excluded = f"already in collection: track {owned_id or track_id}"
        elif blocked:
            names = ", ".join(m["name"] for m in matches if m["preference"] == "block")
            excluded = f"producer blocked: {names}"
        for trait in self.traits:
            value = judged.get(f"trait_{trait.name}")
            values[f"trait_{trait.name}"] = value
            if value is None:
                continue
            contributions[f"trait:{trait.name}"] = (
                trait.weight * self.settings.trait_scale * (2 * value - 1)
            )
            if excluded is None and trait.exclude_above is not None and value > trait.exclude_above:
                excluded = f"trait {trait.name} {value:.2f} > {trait.exclude_above}"
            if (
                excluded is None
                and trait.require_above is not None
                and value <= trait.require_above
            ):
                excluded = f"trait {trait.name} {value:.2f} <= {trait.require_above}"
        if judged.get("intent") is not None:
            values["intent"] = judged["intent"]
            contributions["intent"] = self.settings.intent_weight * (2 * judged["intent"] - 1)
        contributions = {
            name: round(float(value), 4) + 0.0 for name, value in contributions.items()
        }
        track = self.corpus.tracks[track_id]
        return Scored(
            track_id=track_id,
            artist=track["artist"],
            title=track["title"],
            score=round(sum(contributions.values()), 4),
            contributions=contributions,
            excluded=excluded,
            values=values,
        )

    def queue(self, limit: int | None = None, intent: str | None = None) -> dict:
        size = limit or self.settings.queue_size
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
                intent_judge = Judge(
                    self.db,
                    self.judge.backend,
                    offline=self.judge.offline,
                    persist=self.judge.persist,
                    workers=self.judge.workers,
                    progress=self.judge.progress,
                )
                question = intent_question(intent)
                requests = [
                    (item.track_id, evidence, [question])
                    for item in eligible
                    if (evidence := evidence_card(self.corpus, item.track_id))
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
            rescored = [self.score(item.track_id, judged[item.track_id]) for item in eligible]
            excluded += [item for item in rescored if item.excluded]
            eligible = [item for item in rescored if not item.excluded]
        elif intent:
            notes.append("intent ignored: the judge is disabled")
        ranked = sorted(eligible, key=lambda s: (-s.score, s.track_id))
        explore_count = round(size * self.settings.exploration_share) if size > 1 else 0
        band = ranked[: size - explore_count]
        rest = ranked[len(band) :]
        explore_count = min(explore_count, len(rest))
        # Evenly spaced picks across everything below the band, so labels cover all scores.
        exploration = [
            rest[int((index + 0.5) * len(rest) / explore_count)] for index in range(explore_count)
        ]
        for item in exploration:
            item.exploration = True
        items = []
        for rank, item in enumerate(band + exploration, start=1):
            entry = item.as_dict() | {"rank": rank}
            entry["links"] = self.corpus.links(item.track_id)
            entry["facts"] = self._summary(item.track_id)
            items.append(entry)
        if not intent:
            slots = {
                str(i["track_id"]): "exploration" if i["exploration"] else "top" for i in items
            }
            with self.db.connect() as conn:
                self.db.settings.put(conn, LAST_QUEUE_KEY, slots)
        spend = self.judge.spend() if self.judge else None
        if spend is not None and intent_spend is not None:
            for key in ("requests", "input_tokens", "errors"):
                spend[key] += intent_spend[key]
            spend["usd"] = round(spend["usd"] + intent_spend["usd"], 4)
            spend["first_error"] = spend["first_error"] or intent_spend["first_error"]
            spend["unavailable"] = spend["unavailable"] or intent_spend["unavailable"]
        return {
            "items": items,
            "candidates": len(stage),
            "excluded": len(excluded),
            "exploration": len(exploration),
            "model_version": self.model.version,
            "taste_model": self.settings.taste_model,
            "taste_coverage": activity_taste.profile(self._activity_snapshot, self.settings).get(
                "coverage"
            )
            if self.settings.taste_model == "activity"
            else None,
            "judge": bool(self.judge),
            "fit_coverage": {
                "eligible": len(eligible),
                "known": sum(item.values.get("fit") is not None for item in eligible),
                "unknown": sum(item.values.get("fit") is None for item in eligible),
            },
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
            "facts": self.corpus.facts(track_id),
            "appearances": self.corpus.appearances(track_id),
            "review": self.corpus.reviews.get(track_id),
            "owned": self.corpus.owned(track_id),
            "stored_owned": bool(self.corpus.tracks[track_id]["owned"]),
            "identity": self.corpus.identity.describe(track_id),
            "review_conflicts": self.corpus.review_conflicts,
            "model_version": self.model.version,
            "taste_model": self.settings.taste_model,
            "taste_coverage": activity_taste.profile(self._activity_snapshot, self.settings).get(
                "coverage"
            )
            if self.settings.taste_model == "activity"
            else None,
        }

    def labelled(self) -> list[tuple[int, float, float]]:
        """(track_id, label, sample weight) for every review."""
        weights = {
            "up": (1.0, 1.0),
            "down": (0.0, 1.0),
            "dismiss": (0.0, self.settings.dismissed_weight),
        }
        return [
            (track_id, *weights[verdict])
            for track_id, verdict in sorted(self.corpus.review_labels.items())
            if track_id in self.corpus.tracks
        ]

    def train(self) -> dict:
        """Refit learned weights from reviews and store a new model version."""
        labelled = self.labelled()
        counts = {
            verdict: sum(1 for t, _, _ in labelled if self.corpus.reviews[t] == verdict)
            for verdict in ("up", "down", "dismiss")
        }
        model = Model(
            semantics=activity_taste.semantic_version(self.settings),
            weights=dict(self.priors),
            version=self.model.version + 1,
            trained_at=now(),
            labels=counts,
        )
        positives = sum(1 for _, label, _ in labelled if label == 1)
        negatives = len(labelled) - positives
        if positives >= MIN_EACH_CLASS and negatives >= MIN_EACH_CLASS:
            judged = self.judgements([track_id for track_id, _, _ in labelled])
            rows = [
                learned_vector(
                    self.corpus.features(t) | {"fit": judged[t].get("fit")},
                    self.corpus.feature_names,
                )
                for t, _, _ in labelled
            ]
            prior = [self.priors[name] for name in self.learned]
            bias, weights = fit_logistic(
                rows, [label for _, label, _ in labelled], [w for _, _, w in labelled], L2, prior
            )
            model.bias = bias
            model.weights = dict(zip(self.learned, weights, strict=True))
            model.status = "trained"
            model.trait_suggestions = self._suggest_traits(labelled, judged, rows)
        with self.db.connect() as conn:
            self.db.settings.put(conn, MODEL_KEY, model.as_dict())
        self.model = model
        return model.as_dict() | {"popularity": model.popularity()}

    def _suggest_traits(
        self,
        labelled: list[tuple[int, float, float]],
        judged: dict[int, dict[str, float | None]],
        rows: list[list[float]],
    ) -> dict[str, float]:
        """Suggest trait weights from reviews; they are reported, never applied."""
        traits = [
            trait
            for trait in self.traits
            if any(judged[t].get(f"trait_{trait.name}") is not None for t, _, _ in labelled)
        ]
        if not traits or not self.settings.trait_scale:
            return {}
        extended = [
            row + [2 * (judged[t].get(f"trait_{trait.name}") or 0.5) - 1 for trait in traits]
            for row, (t, _, _) in zip(rows, labelled, strict=True)
        ]
        prior = [self.priors[name] for name in self.learned] + [
            trait.weight * self.settings.trait_scale for trait in traits
        ]
        _, weights = fit_logistic(
            extended, [label for _, label, _ in labelled], [w for _, _, w in labelled], L2, prior
        )
        return {
            trait.name: round(max(-1.0, min(1.0, weight / self.settings.trait_scale)), 2)
            for trait, weight in zip(traits, weights[len(self.learned) :], strict=True)
        }

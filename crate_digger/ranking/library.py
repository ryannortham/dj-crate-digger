"""An offline ranking reused while the catalogue and frozen assessment inputs are unchanged."""

from collections import OrderedDict

from crate_digger.ranking import artists, feedback
from crate_digger.ranking.scorer import Ranker, Scored


class LibraryRanker(Ranker):
    """The library cache serialises access and replaces this object on evidence changes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._scores = {}
        # A changed batch of candidates must still be probed by its exact new input.
        self._batches = OrderedDict()

    def _batch(self, ids):
        if ids in self._batches:
            self._batches.move_to_end(ids)
            return self._batches[ids]
        result = super()._batched_judgements(list(ids), self.judge)
        batch = {tid: row.get("fit") for tid, row in result.items()}
        self._batches[ids] = batch
        if len(self._batches) > 256:
            self._batches.popitem(last=False)
        return batch

    def _batched_judgements(self, track_ids, judge, scope="candidates"):
        from crate_digger.ranking.requests import fit_groups

        if judge is not self.judge or scope != "candidates":
            return super()._batched_judgements(track_ids, judge, scope)
        return {
            tid: {"fit": value}
            for group in fit_groups(self, track_ids)
            for tid, value in self._batch(tuple(group)).items()
        }

    def score(self, track_id, judged=None):
        if judged and "intent" in judged:
            return super().score(track_id, judged)
        key = (judged or {}).get("fit"), track_id in self._using_retained
        saved = self._scores.get(track_id)
        if saved is None or saved[0] != key:
            saved = key, super().score(track_id, judged)
            self._scores[track_id] = saved
        return saved[1]

    def refresh_reviews(self, corpus):
        before = self.corpus.review_labels
        self.corpus = corpus
        self.feedback = feedback.LocalFeedback(
            self.corpus, self.assessment_snapshot, self._artist_adjustments
        )
        self._invalidate_votes(before)

    def export_index(self):
        return {
            "date": self.corpus.today.isoformat(),
            "reviews": list(self.corpus.review_labels.items()),
            "batches": [(ids, list(batch.values())) for ids, batch in self._batches.items()],
            "scores": [(key, vars(row)) for key, row in self._scores.values()],
        }

    def restore(self, checkpoint):
        for ids, values in checkpoint["batches"]:
            self._batches[tuple(ids)] = dict(zip(ids, values, strict=True))
        self._scores = {
            row["track_id"]: (tuple(key), Scored(**row)) for key, row in checkpoint["scores"]
        }
        if checkpoint.get("date") != self.corpus.today.isoformat():
            # Only freshness depends on the calendar. Reuse exact assessments and
            # frozen contributions, including when a source reported a future date.
            for _, row in self._scores.values():
                age, freshness = self.freshness(row.track_id)
                row.values["days_since_seen"] = age
                if age is not None:
                    row.contributions["freshness"] = round(freshness, 4) + 0.0
                    row.score = round(sum(row.contributions.values()), 4)
        self._invalidate_votes(dict(checkpoint["reviews"]))

    def _invalidate_votes(self, before):
        after = self.corpus.review_labels
        changed = {tid for tid in before.keys() | after.keys() if before.get(tid) != after.get(tid)}
        if not changed:
            return
        affected_people = {
            pid
            for tid in changed
            for people in artists.candidate(self.corpus, tid).values()
            for pid in people
        }
        for tid in list(self._scores):
            if tid in changed or any(
                affected_people.intersection(people)
                for people in artists.candidate(self.corpus, tid).values()
            ):
                del self._scores[tid]

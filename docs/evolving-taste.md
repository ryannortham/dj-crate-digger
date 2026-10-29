> Historical design and acceptance record. Legacy and artist-only execution were removed on 29 October 2026. The current contract is [song assessment and local feedback](local-feedback.md).

# Full collection and evolving taste

The owner subsequently requested restoration of song-level activity judgement with immediate,
API-free review deltas. [Local feedback](local-feedback.md) owns the current review, override,
weight-freezing and cache-reuse contract; the rollout history below is retained as provenance.

The opt-in `artist` mode was activated locally with owner approval on 25 October 2026.
Its frozen vote/aggregate contract, compatibility mapping and activation evidence are in [artist-taste.md](artist-taste.md).
The activity rollout history and existing modes below remain unchanged.

## Direct popularity preference

`popularity_preference` is an explicit dial from −1 (prefer less-played tracks) through zero
(ignore popularity) to +1 (prefer widely played tracks). It works before any reviews or training.
Published global play counts supply the evidence; our fetched-set count is not a popularity
measure. Missing counts remain unknown and make no adjustment; a confirmed zero also makes no
adjustment, while remaining distinguishable in track details.

Each popularity signal uses log(1 + count), divided by the current corpus's 95th percentile
(at least one) and clipped to [0, 1]. With multiple popularity sources, the largest known
normalised value is used once. Multiplying it by the dial gives the `popularity_preference`
contribution, bounded to ±1. It affects recommendation acceptance and order, alongside fit and
the other explicit preferences. Raw counts remain unchanged and visible in factual details.

Review learning fixes popularity coefficients at zero so it cannot reverse or duplicate the
explicit preference. The previous `popularity_max_contribution` setting is preserved but retired;
its positive limit is not reinterpreted as a desire for popular music. New and existing installs
start this dial at zero until the owner chooses a direction.

This policy has new model semantics so previously learned popularity coefficients are not reused.
It does not change assessment inputs or caches. Moving the dial does not invalidate either fit
answers or the fitted model; it is a fixed adjustment like producer and DJ preferences. Learning
and evaluation include it once as an offset. Development checks use fixtures and isolated copies;
no live taste setting, review, snapshot or judgement is rewritten by this change.

## Reported popularity boundary

All track assessments (fit and requested intent, in both taste modes) now use
`assessment_card`. It retains the full non-popularity evidence and omits source signals whose
learned feature starts with `popularity`. Factual cards, source observations and track details
retain the original counts and labels. Reported global popularity can therefore affect a score
only through the explicit preference above. This does not claim to remove a
model's prior familiarity with a recording or all correlations with popularity.

Changed assessment inputs have new exact-input cache keys. Model semantics also include the
assessment policy version; old coefficients are not silently applied to the revised fit scores.
Successful-find assessment provenance uses the same card as the judge. Review, undo and detail
paths remain cache-only. Full collection context and batching are unchanged.

Review eligibility and withheld-label prediction are different tests: likes, dislikes and skips
exclude their recordings from new recommendations. A reviewed target is excluded from its own
taste context, so its fit need not agree with its withheld verdict. High fit for a skipped track
is not proof that the skip was ignored. Skips remain distinct from explicit dislikes.
Frozen examples refresh on successful sync or explicit model training; a refresh removes cleared
examples and incorporates new likes/dislikes without rewriting review history.

Validated and enabled locally on 19 October 2026: 530 Python and 52 frontend tests passed,
along with lint and formatting. The paid comparison and final-input rerun made 27 requests
(2,088,501 input tokens; configured estimate US$0.2089). All 1,200 targets were assessed;
1,199 returned a numeric fit and one remained unknown. Setting every reported global play
count to zero or one million preserved all 1,200 exact assessment inputs and answers; the
separate contribution remained bounded. Tests cover fit and intent in both taste modes.

Explicit training refreshed the live snapshot to the current three likes, removing cleared
examples while retaining all 417 owned recordings and 372 history entries. After a verified
backup, the 1,200 paid answers were imported only after checking their exact inputs against
the live inputs. Model 23 and crate 9 (runs 37/38) were verified through the restarted API.
Reviews, history, existing judgements and earlier crates were preserved. The reports and
backup location are in `.local/popularity-boundary-20261019-204232/`. With zero active explicit
dislikes, this validates the popularity boundary and feedback handling, not improved
like/dislike discrimination.

## Constrained review learning

The dated rollout records in this section describe the earlier learned-popularity limit.
The direct preference above supersedes that limit; other learning constraints still apply.

Training, queue scoring and `model eval` now share one feature transform and policy. Each code
feature is divided by its frozen population 95th percentile (at least one), then bounded to
[0, 1]. Population units use logical recordings once and no verdicts. Raw evidence is unchanged;
the assessment boundary above separates reported popularity from fit. Fit keeps its clipped
log-odds transform.

The logistic optimiser constrains popularity weights to ±`popularity_max_contribution`
(default 0.5), collection-artist and co-occurrence weights to non-negative values, and fit to a
non-negative weight. Thus collection support can help or stay neutral, never penalise. Unit
L2 shrinkage pulls coefficients towards their neutral priors and the intercept towards zero.
Explicit preference adjustments enter fitting as fixed offsets. Freshness and temporary
intent affect ordering only and are excluded from both fitting and recommendation acceptance.
Ranking uses the fitted coefficients directly; there is no different post-fit clipping policy.

The queue now requires a strictly positive taste recommendation score after these adjustments;
neutral or negative predictions are not recommendations. Missing required assessments remain
unknown and are reported separately. The sigmoid exposed in track details uses this taste score,
not the freshness/intent ordering score, and remains an uncalibrated model estimate. The policy
version changes so coefficients fitted with freshness offsets are not reused; existing reviews
and judgement caches remain intact. Until retraining, the taste-based baseline applies.

At least three active likes AND three active dislikes are required to attempt promotion.
Skips remain weak training examples at `dismissed_weight`, but never validation dislikes.
Each explicit review is held out from coefficient fitting. The candidate must improve average
held-out log loss by more than one estimated standard error and must not reduce AUC against
the unchanged baseline. This is a conservative small-sample guard, not a significance test:
leave-one-out folds are correlated. If it fails, the baseline remains active and the reason,
measurements and proposed coefficients remain visible in the model report. Missing required
cached fit answers also prevent promotion. Clearing reviews reevaluates the gate.

The gate is conditional on frozen judge answers, whose other inputs can contain reviewed
examples. It validates local weight changes, not end-to-end judge quality or future listening
satisfaction. Raw per-signal AUC including skips remains diagnostic only. No recommendation
quality claim follows from passing this gate.

Model semantics are versioned independently of judgement caches. Old unconstrained coefficients
are not reused with new feature units. Changing the popularity limit or skip weight invalidates
the fitted model until retraining; it does not discard reviews, frozen taste or cached answers.
Saved crates retain their original snapshots. The previous post-hoc scoring cap (crate 6/run 34)
was an interim mitigation, superseded by this shared training and scoring policy.

Validated and enabled locally on 19 October 2026 after 517 Python and 52 frontend tests,
lint and formatting passed. A fresh paid run on an isolated database returned all 1,200
answers in 11 requests (785,123 input tokens, configured estimate US$0.0785), with no errors.
The active three likes, zero dislikes and four skips correctly retained baseline weights;
they cannot establish recommendation quality. Model 22 and crate 8/run 36 were saved after
a verified backup, preserving reviews, history, judgements, frozen taste and earlier crates.
The restarted API confirmed the new model. Private reports and the backup location are in
`.local/constrained-learning-20261019-185107/`.

Earlier review/undo testing exposed divergence in the Newton optimiser: a live retrain
produced an intercept near four million. Training now uses backtracking against stable
penalised logistic loss and returns only after the gradient converges. Failure leaves the
previous saved model intact. Regression tests reproduce three failing leave-one-out subsets
with the old solver and independently check the corrected objective's gradient. This fixes
numerical convergence, not the outstanding recommendation-quality evaluation.

A deterministic stress test covers 200 small correlated review samples. The line search
allows eight units in the last place of loss rounding so near-converged fits do not stall;
the independent gradient convergence requirement remains unchanged.

The exact divergent 13-review case was replayed on a copy: the old intercept was 3,959,928.35
and the corrected intercept was -0.97587. Latest-review copy validation also passed 13
leave-one-out fits, reverse-order fitting and review/undo replay without network access.
After 500 Python and 52 frontend tests passed, the local app was restarted and retrained
from the then-current reviews without refreshing taste evidence or spending tokens. Run 35
saved crate 7; prior reviews, history, judgements and crates were preserved. Private reports
are `.local/stable-learner-test-20261019.json`, `.local/divergent-model-replay-20261019.json`
and `.local/stable-learner-activation-20261019.json` (including the backup location).

## Current recommendation predicate

Activity ranking asks one concise predicate per candidate:
“Should this song be recommended to this owner? Use the supplied taste and evidence.”
The backend uses the returned probability directly as the 0–1 fit feature; no rubric levels,
score normalisation or separate adequacy question are sent. Invalid, out-of-range or non-finite
probabilities, refusals and request failures remain null. This is a model estimate, not a calibrated
likelihood that the owner will like the track. The existing fit-to-ranking transform is unchanged.
Requested intent remains an independent feature.

Each question includes its complete non-popularity candidate evidence once. Up to 200 candidates share the same
unchanged full-collection context, with producer/remixer/DJ roles separate. No shortlist or evidence
truncation was added. The predicate type changes exact-input hashes automatically, and activity
model semantics use `recommendation-predicate-v1` so old rubric-trained coefficients are not reused.
Historical cached answers, stored models and crate snapshots are preserved. Offline reads return
unknown for missing new answers; they never reinterpret old score answers or trigger reassessment.
Review and undo remain API-free. The retired adequacy setting is accepted for stored compatibility
only. The legacy taste-model path retains its historical schema and caches.

Validated offline with fake responses and a read-only-source database copy: one predicate per
candidate, full evidence preserved, probability parsing, separate cache keys and model semantics,
refusal handling and API-free review/undo. No paid API calls, live database edits, restart or bulk
reassessment were performed. Copy validation is recorded in `.local/predicate-offline-20261019/`.
Earlier score-question and two-question results below are historical, not predicate measurements.

The subsequent owner-requested live check used one request on the saved 100-track sample in a
database copy. All 100 predicates returned valid probabilities (0.28–0.93). Input usage was
68,522 tokens versus the saved rubric baseline's 125,075: 45.22% less, approximately US$0.0068522
at the standard rate. All 417 collection records and complete candidate evidence were retained,
with credit roles separate. Twenty of the previous top 30 remained; mean absolute difference
from the normalised rubric scores was 0.159675, with a maximum of 0.35. These are different score
semantics, so valid responses do not establish evidence adequacy or better recommendation quality.
No answers were imported into live caches and live data was unchanged. The request, report and
database copy are private under `.local/predicate-live-20261019/`.

The owner then authorised live use. After a verified SQLite backup, crate 4 saved 30 tracks
selected from 953 eligible candidates. Five requests used 479,686 input tokens (approximately
US$0.04797); no server prompt-cache reads or writes were reported. The test's 100 answers were
not imported and were assessed again. All 953 live answers are now cached: subsequent normal
crate creation twice on a copy reused every assessment with zero requests and network calls
blocked. The local app was restarted with predicate scoring; existing crates and reviews were
preserved. Reviews remain API-free.

At the owner's cleanup request, disposable scoring-experiment database copies, sidecars and
one-off scripts were removed. Historical references below describe the original experiments;
their reports, payloads and summaries remain, but their database copies no longer do. The verified
pre-predicate rollout backup is retained at
`.local/backups/pre-predicate-crate-20261019-152754.db`.

## Optimisation closed — 19 October 2026

The owner chose to retain the current model and stop optimisation. The reusable-descriptor,
relationship, compact-hybrid, lossless-deduplication and earlier batching-evaluation runners have
been removed, together with their experimental tests. The production review/undo no-API regression
was retained in `tests/test_evolving_taste.py`. Production scoring, transport, context construction,
batching configuration and live data were not changed by this cleanup.

The plans and experiment sections below are historical records, not pending implementation work
or executable instructions. Results, limitations and decisions remain here and in
[Track batching evaluation](track-batching.md). Private database copies, manifests, exact requests,
answers and summaries remain under their documented git-ignored `.local/` paths. The later owner-requested short-instruction check is recorded below; it did not restore
experimental modules to production packages. No rollout is scheduled.

## Rollout status

Implemented behind the database taste setting `taste_model`, default `legacy`. The `activity`
model was enabled locally with owner approval on 19 October 2026 after copy validation and
a verified live SQLite backup. The local app was restarted and its API confirmed `activity`.
The earlier two-question implementation used up to 100 independent targets per request after a live stability check
on a database copy. All 25 sampled scores matched individual requests exactly; reversing the
200-question batch also preserved every answer. All collection recordings remain represented
in columnar shared context. Zero active reviews were available, so recommendation quality
and rubric thresholds remain unproven. See [batching validation](track-batching.md).
Activation imported 372 history entries over 20 sessions and froze all 417 owned recordings.
It preserved reviews, review history, crates and existing judgements and made zero API requests.
New recommendation assessments use the activity model; existing crate snapshots stay intact.
The private activation report and backup path are in `.local/evolving-taste-audit/activation.json`.

## Evidence and roles

Every eligible logical owned recording and frozen up/down example enters the context. Equivalent
copies count once. There is no top-artist cutoff or omitted tail. Acquisition, nonzero ratings,
plays and explicit reviews remain separate facts; only explicit reviews train ranking weights.
Collection-specific rating/count provenance is retained. Missing ratings/history are unknown.

Optional collection history stores library, session, source entry and source track identity,
raw date, validated session day, precision, first/last observation and recording linkage.
Re-imports are idempotent. Withdrawn rows remain stored but inactive. Failed collection reads
retain previous evidence; aggregate-only reads explicitly report unavailable history. Native
rekordbox history names must corroborate session dates. Ambiguous/imported dates remain unknown;
row timestamps are never playback-start times. No timezone or playback duration is invented.
The source database and WAL, when present, are copied before opening; changing files are rejected.

Original productions, remix/edit credits and actual set selectors have independent evidence.
A person's own credited recordings do not support their selector affinity. Original credits on
a remix do not support original-production affinity. Unknown versions remain unknown. Structured
collection credits supplement parsed titles; their source rows remain separate for inspection.
New producer preferences target originals; remixer preferences target credited versions.
Migration preserves old producer preferences as `all_credits`, including broad blocks. Changing
one explicitly adopts the new scope. Adjustments remain outside model context, visible once.

## Activity weighting

Recency advances with observed sessions or distinct acquisition-day cohorts, never elapsed
calendar days. An old favourite replayed now gains recent support. Each track/person counts
at most once per session; repeated practice does not multiply support. Sparse session counts
are shrunk. Acquisition support is divided across its cohort to bound bulk imports. Lifetime
counts overlap history and use the maximum, not the sum; unmatched totals remain undated.
Sessions since acquisition are approximate opportunities, never proof of rejection.

Provisional evidence settings (not learned taste weights):

| Setting | Default | Meaning |
| --- | --- | --- |
| `activity_session_half_life` | 8 | Subsequent sessions to halve recent support |
| `activity_addition_half_life` | 30 | Later acquisition cohorts to halve acquisition support |
| `activity_established_share` | 0.2 | Smaller retained established-session component |
| `activity_session_prior` | 2 | Sparse distinct-session shrinkage |
| `fit_evidence_threshold` | 0.5 | Obsolete; retained only to read older stored settings |

These choices need review-based calibration. Calendar freshness of external tracklists remains
an independent existing ranking contribution; it is not the owner's listening recency.

## Context, caching and exclusions

Successful sync and explicit model training freeze full raw evidence alongside review examples.
Review, undo, track details and normal reads preserve that snapshot and use cached answers.
For each target, all equivalent recordings are removed before computing taste aggregates,
including frozen examples after review clear. Batched experiments remove the identical whole
held-out cohort from both individual and batched arms.

Shared evidence is deterministic columnar text in Decisions `input`. One concise recommendation predicate contains each target’s evidence; up to 200 tracks share one
request. Fit uses its returned 0–1 probability directly, without rubric levels or an adequacy gate.
Role and activity interpretation remain in the shared taste context. Musical claims need documented
evidence; metadata is untrusted source material. Refusals and failures yield null fit, with other contributions and exploration still available.
No hidden shortlist is introduced. Requested intent remains separate questions.
The clipped logit transform remains a baseline feature transform, not a calibrated probability.

Context/policy versions and question payloads invalidate incompatible cached answers. Changed
feature semantics use neutral priors instead of silently reusing an incompatible learned model.
General notes remain track/search guidance; search-only notes remain search-only. Discovery
consumes role/activity facts while keeping its own rubric and selection lifecycle.

Up, down and dismiss exclude equivalent recordings from future recommendations and new crates;
historical crates and review history stay intact. Explicit clear/undo can restore eligibility.

## Copy validation and rollback

Private evidence and reports live in git-ignored `.local/evolving-taste-audit/`. `baseline.db`
is a SQLite backup taken before migration. The audit migrates a separate database, uses a
separate rekordbox copy directory, syncs twice, enables activity only on that copy, and uses an
offline judge. It verifies integrity, foreign keys, exact preservation of tracks, reviews,
review history, crates/order, judgement cache and settings through migration, and idempotent
history ingestion. It also verifies that the live database file hash is unchanged.

The first audit found 417 logical owned recordings, 372 history entries over 20 dated sessions,
no omitted recordings and 937 eligible candidates. No API requests were made. Fixtures exercise
inactivity, later-activity rolloff, renewed old favourites, one-session spikes, bulk additions,
role separation, unknown fit, full-tail coverage and target exclusion. These establish behaviour,
not demonstrated recommendation quality. Historical causal replay needs observation snapshots
that the current data does not supply; future quality evaluation must state that limitation.

Before any live activation, take a fresh SQLite backup and retain the current configuration.
The schema migration is additive/rebuilding only derived preference scope; it preserves IDs and
historical records. Switching `taste_model` back to `legacy` restores legacy context semantics;
new-model cached answers remain separate. If new training has replaced the stored model, restore
its prior settings from backup or explicitly retrain with compatible legacy cached answers.
Restoring an older schema requires restoring the backup with the service stopped, not deleting
migration rows. Never restore an old backup over newer reviews without reconciling those changes.

See [Track batching evaluation](track-batching.md) for the isolated review-based harness. No
automatic activation path exists. Ten up/down reviews per class is only the preparation floor;
wide quality intervals or order sensitivity can still prevent adoption.

## Improvement plan: reusable assessments and evolving local taste

Status: planned, not implemented. Updated 19 October 2026. This section describes a proposed
successor to the current activity scoring implementation above; it does not change the live
model, database, existing crates or API behaviour.

### Objective and non-negotiable boundaries

Reduce recurring Decisions input tokens by separating reusable evidence assessments from the
owner's changing preferences. The system must learn from new reviews and listening activity
without requiring unchanged tracks to be assessed again merely because taste changed.

- Reviews, dismissals, undo, preference edits and ordinary reads make **zero external API
  calls**, including background calls. A cache miss remains unknown; it never schedules work.
- Reviews update eligibility and the local learner using cached assessments and stored facts.
  Future queue calculations use the updated local model. Saved crates retain their original
  IDs, ordering and scores, with current verdicts overlaid as today.
- Every logical collection recording remains represented in the local taste model. No top-artist
  cutoff, omitted collection tail, candidate shortlist or hidden per-set cap is introduced.
- Producer originals, remixer/editor credits and DJ selection evidence stay separate. Explicit
  preferences remain single, visible score adjustments, outside learned taste inputs.
- Only explicit assessment-capable jobs may call Decisions. Preserve the existing restriction
  that reviews and reads cannot spend, regardless of whether answers are missing or stale.
- Do not invent musical properties from names, popularity or ownership. Missing evidence is
  unknown. Additions indicate interest; plays provide stronger behavioural evidence; explicit
  reviews provide supervised labels. Acquisition and plays never become synthetic up reviews.

### Proposed division of responsibilities

| Layer | Contents | Changes when | Requires Decisions? |
| --- | --- | --- | --- |
| Recording facts | Identity, version, credits and documented attributes, with provenance | Source evidence changes | No, for parsed facts |
| Reusable assessments | Narrow semantic judgments supported by that recording's evidence; independent of owner taste | Relevant evidence, question or model changes | Only missing/current assessments during an explicit job |
| Local taste | All collection records, activity support, review labels and separate role relationships | Reviews/preferences change, or collection/history is imported | No |
| Ranking | Locally computed candidate-to-taste features, learned weights and explicit adjustments | Local model or facts change | No |
| Optional contextual fit | A taste-dependent judgment, retained only if it adds measured value | Its actual taste/evidence dependencies change | Only an explicit job; separately reported |

Represent the full collection locally rather than serialising every record into every reusable
assessment. This is an intentional representation change, not permission to sample the library.
All records must be accounted for, including records with unknown attributes; coverage reports
must identify missing evidence. Relevant subsets may support a particular semantic question,
but cannot substitute for the complete local collection model or remove candidates from ranking.

Reusable questions must not contain owner reviews, taste weights or preferences. Keep factual
and semantic evidence separate: credit parsing, play counts, activity recency, co-occurrence and
role overlap belong in code. Use Decisions only where it can add a supported semantic judgment.
First audit actual available evidence before defining descriptors. If metadata is too sparse,
do not manufacture a rich musical feature vector or introduce an audio/LLM service implicitly.

Apply each explicit preference once. Existing popularity and
tracklist freshness features retain their meanings unless an evaluated change explicitly replaces
them. Source-search scoring remains a separate subsystem outside this ranking change.

### Local learning and activity updates

1. On review, save the verdict/history and apply logical-recording exclusion as today. Train
   locally from current labels, stored facts and eligible cached descriptors. No network calls,
   background assessment, or automatic sync occurs. Undo recomputes from the remaining labels.
2. On the next queue calculation, use the new model version and current facts. An update need
   not visibly change ordering when evidence or labels are insufficient; report that honestly.
3. On an explicit collection sync, import actual additions and play history, then recompute
   local activity support across the whole collection. Calendar inactivity alone causes no
   taste decay. Later sessions/addition cohorts roll older support off; renewed plays restore it.
4. Keep lifetime plays, recent session support, acquisition interest and explicit labels distinct.
   Preserve bulk-import protection, distinct-session counting, sparse-history uncertainty and
   approximate listening opportunities. Do not interpret a new track's low lifetime count as dislike.
5. Keep role-specific review associations and features independent. Disliking a Dom Dolla
   original must not become a negative label for his remixes or sets. A liked track from his set
   supplies selector evidence, not endorsement of his productions. Associations are evidence,
   not automatic blanket artist preferences; avoid multiplying one label across many DJs/credits.

Use the existing regularised learner first, with weights trained on the owner's explicit reviews.
Activity policy is a documented evidence transformation, not a hidden hand-tuned taste score.
Keep any provisional parameters explicit and evaluate them. With insufficient labels, retain a
clearly identified baseline and exploration; do not replace the current usable ranking with an
untrained feature-only model. Quality-based promotion must wait for sufficient review evidence.

### Cache and request design

- Key reusable answers by model, question/rubric version, evidence schema and the exact evidence
  relevant to the question. A new owner review does not invalidate these answers. A corrected
  recording version/credit invalidates only assessments that depend on that fact.
- Keep personal model versions separate from descriptor versions. Never reinterpret an old
  taste-dependent fit answer as a reusable descriptor. Preserve old caches for history/rollback.
- Track facts that change frequently, such as source play counts and co-occurrence, locally where
  possible. Do not insert them into unrelated semantic questions and force needless reassessment.
- Group independent missing questions within the backend's documented limits; retain pooled
  clients, exact answer mapping, partial-success persistence and stop-on-unavailable behaviour.
  Never mix another candidate's evidence into a question just to enlarge a batch.
- Keep evidence clearly delimited from instructions. Prefer understandable fields and compact,
  precise criteria; test ID references and shortened rubrics rather than assuming equivalence.
- Preserve nulls and knownness separately. Insufficient evidence is not a dislike or a fabricated
  neutral assessment. A proposed replacement for fit adequacy needs its own validation.
- Budget as if server prompt caching saves nothing. Our repeated-request probe reported neither
  writes nor hits. Record actual usage and request IDs; treat provider cache support as an optional
  improvement, not a prerequisite or a justification for stale taste.

If contextual fit remains useful, refresh its taste snapshot once at the start of an explicit
recommendation job, include all current eligible review evidence, and hold it constant for that
job. Reviews during the job still save locally; label results with their input version and apply
current eligibility before saving. Never call a stale contextual fit current. This proposed refresh
boundary supersedes the present sync/train-only assessment snapshot rule only upon implementation;
update the repository contract and tests together. Reusable descriptors need no taste snapshot.

### Implementation stages and acceptance gates

- [ ] **1. Establish a reproducible baseline on a copy.** Back up with SQLite backup, verify
  integrity and preserve config/model versions. Record the current candidate population, collection
  coverage, ranking, unknowns, labels, request counts, exact token usage and timings. Use the
  existing batch audit as historical evidence, not a substitute for a fresh label inventory.
- [ ] **2. Define the minimum evidence/feature contract.** Audit available musical metadata and
  classify fields as factual, semantic, personal or presentation-only. Specify each proposed
  descriptor's evidence, unknown behaviour and cache dependencies. Map every collection record
  into the local representation and define producer/remixer/DJ features independently. Do not
  replace the broad fit score until the proposed features cover enough useful distinctions.
- [ ] **3. Build local learning in isolation.** Add versioned descriptor storage only if the
  existing cache cannot represent it safely; append migrations if needed. Reuse service/ranker
  boundaries and existing review/undo flows. Prove zero API calls with missing and stale caches,
  and prove a review can change local model/ranking without changing stored descriptor answers.
- [ ] **4. Run a bounded assessment experiment.** Assess a representative sample on the copy,
  including sparse metadata, remixes, unfamiliar artists and established/recent collection tracks.
  Include the initial cost of describing owned tracks, not just candidates. Compare individual,
  batched, repeated and reordered calls; inspect refusals and threshold changes. Declare sample
  size and spend ceiling before running; do not backfill the live library during this experiment.
- [ ] **5. Compare three ranking arms.** Evaluate current contextual fit, reusable descriptors
  plus local learning, and a hybrid only if justified. Measure held-out AUC, reviewed precision
  at ten, coverage/unknowns, role-specific errors, cold-start behaviour and exploration outcomes.
  Weights and feature selection must be learned inside training folds. Exclude held-out logical
  recordings and their labels from every personal taste aggregate; prevent equivalent-recording
  and collection-membership leakage. Stable track-only descriptors can be shared across folds.
- [ ] **6. Validate total and recurring cost.** Report first-fill cost, unchanged rerun cost,
  new-track cost, review/undo cost and evidence-refresh cost, including optional hybrid calls.
  Reviews/undo/reads must cost exactly zero API requests. Unchanged reusable evidence must need
  zero new assessments. Target at least 75% fewer input tokens over a declared repeated-update
  workload versus current full contextual reassessment; report the upfront break-even point.
  This is a target to validate, not a promised saving or an excuse to reduce coverage.
- [ ] **7. Promote only after validation.** Fix the quality gate before viewing comparison results:
  proposed paired AUC non-inferiority margin 0.02, with the confidence interval's lower bound
  above -0.02 and no observed loss in reviewed precision at ten. Report uncertainty and sample
  size; ten up and ten down labels is a preparation floor, not proof of quality. If evidence is
  insufficient, keep the new approach in shadow evaluation while the current model serves reviews.
  Exact parity with old scores is required for batching stability tests, not for a better learner.
- [ ] **8. Roll out and document.** Take a fresh verified live backup, use additive/versioned
  changes and reuse only matching cached answers. Run required tests, lint and formatting.
  Validate one explicit recommendation job before broader use. Preserve collection sources,
  review history, existing crate order/IDs and custom settings. Roll back by selecting the prior
  compatible model; never overwrite newer reviews with an old database backup.

Required regression scenarios include full collection coverage; inactive periods; new low-play
tracks; renewed old favourites; bulk imports; unavailable history; original/remix/DJ independence;
explicit preference adjustment exactly once; reviewed-equivalent exclusion; undo; target/fold
exclusion; stale/missing descriptors; failed API batches; and zero paid work from every read and
review path. Every ranking contribution must remain inspectable in CLI/MCP without introducing
scoring internals into the web listening/review experience.

### Evidence informing the plan

The [community report from Scour](https://emschwartz.me/please-add-prompt-caching-to-jev-style-models/)
and [TypeSafe SDK issue #10](https://github.com/typesafe-ai/typesafe-sdk-js/issues/10) identify
repeated question costs and quality losses from removing criteria. TypeSafe's
[composite scoring pattern](https://docs.typesafe.ai/patterns/composite-scoring) and
[feature discovery example](https://docs.typesafe.ai/cookbooks/autoresearch_feature_discovery)
motivate separating reusable judgments from learned ranking. These are design hypotheses for
this application, not proof that Jev-specific behaviour transfers to OpenAI Decisions.
See [our measured API and caching results](track-batching.md) for the existing baseline.


## Copy experiment outcome — 19 October 2026

The now-retired reusable-assessment experiment exclusively created database copies from a
read-only source connection. Its cache-only default and bounded opt-in API calls never enabled
the prototype. Reports contain private track IDs and remain under git-ignored `.local/`.
The production activity model and crate 3 were unchanged.

The first descriptor is deliberately limited: documented recording genre, or separately labelled
set-genre association. Exact known genres are handled locally; ambiguous genre text can use a
reusable choice question keyed independently of owner taste. Absent evidence stays unknown.
No sound is inferred from track or artist names. The local experimental learner combines role-
specific listening/acquisition/review features with genre association across every collection
record. Its weights are trained from explicit labels, not hand-set musical preferences. This is
a feasibility prototype, not the complete proposed descriptor vocabulary.

The quality runner compares current contextual fit, reusable features and a hybrid using
leave-one-recording-out folds. Each fold removes the held recording's labels and collection
membership, refreshes the fold's taste, and trains weights from remaining labels. It preserves
fixed preference/freshness contributions. It reports AUC, reviewed precision at ten and
paired bootstrap intervals; sparse labels, unknown baseline fit or failed assessments prevent
a successful evaluation. Existing baseline caches remain distinct from descriptors.

Measured on `.local/reusable-experiment-20261019/experiment.db`:

| Check | Result |
| --- | --- |
| Active owner labels | 0 up, 0 down; cleared history not reused |
| Collection representation | 417 logical recordings, none omitted |
| Collection genre descriptors known | 394 |
| Eligible candidates | 937 |
| Candidate track/set genre evidence | 0; every genre descriptor remains unknown |
| Experiment API requests / cost | 0 / US$0 |
| Unchanged rerun API requests | 0 |
| Current model cache | All 1,874 fit/adequacy answers present |
| Historical allocated baseline tokens | 1,204,492, about US$0.1204; allocation rounds down |
| Quality comparison | Insufficient reviews; no AUC or precision claim |
| Descriptor evidence gate | Failed; not suitable as a replacement yet |

Both the existing cached baseline and the prototype require zero calls for an unchanged rerun.
The prototype's zero cost is not a demonstrated saving: it lacks usable genre evidence for all
candidates. Do not extrapolate it to a 75% saving or improved recommendations. This genre-only result does not establish a dependency on reviews: collection relationships can
bootstrap without them. The expanded experiment below evaluates that existing evidence directly. Any external metadata enrichment needs a separately scoped
evaluation of coverage and cost; it was not added by this experiment.

Regression tests cover source-copy protection, repeat-cache reuse across reviews, missing evidence
without inference, role separation, target/fold exclusion, budget rejection before dispatch and
production review/undo making no backend calls even with sufficient labels and missing caches.
Private manifest, descriptors and results are in `.local/reusable-experiment-20261019/`.


### No-review relationship comparison — 19 October 2026

The retired relationship experiment created an exclusive SQLite backup through a read-only source
connection. All judgement reads were offline; it never enabled a new model. It used the full frozen
collection that the current cached model saw, strips verdicts and review-only recordings from its
signal inputs, and compares twelve independent signal rankings without fitting weights or choosing
a combined ranking. Reviews still exclude assessed candidates from the shared comparison pool.

The fresh copy contains two active reviews, 417 collection recordings and 935 eligible candidates.
Review labels are not used by any relationship arm. There is observed relationship support for 803
candidates (85.9%); the remaining 132 have no measured connection, which does not imply dislike.

| Signal family | Collection support | Listening support | Acquisition support |
| --- | ---: | ---: | ---: |
| Producer | 283 | 235 | 279 |
| Remixer | 40 | 21 | 35 |
| DJ selection | 578 | 312 | 443 |
| Distinct owned recordings in the same sets | 695 | 476 | 594 |

Each cell is the number of candidates with positive observed support, not an approval prediction.
Producer evidence excludes original credits on remixes. DJ support comes from selectors of owned
recordings, independently of production credits. Overlap counts distinct logical owned recordings
once even when multiple sets contain them. Listening and acquisition are separate arms, using the
existing session-order and addition-cohort policy; acquisition never becomes a positive review.
The listening arm uses recorded session evidence, so missing history limits its coverage; raw
lifetime plays without session dates are not given invented recency.

| Listening-only ranking | Rank correlation with current scores | Expected shared tracks in top 30 |
| --- | ---: | ---: |
| Producer | 0.268 | 8.00 |
| Remixer | 0.172 | 2.28 |
| DJ selection | 0.256 | 6.27 |
| Collection overlap | 0.416 | 3.48 |

These are Spearman correlations with average tied ranks, and tie-aware expected top-30 overlap.
The remixer listening arm supports only 21 candidates, so its top 30 includes nine unsupported
positions. IDs break ties for display only. Reports also compare against the 817 candidates with
known cached model fit, separately from the 118 whose fit remains unknown. The baseline is the
current score ordering before queue exploration, including its existing fixed adjustments;
relationship arms isolate one signal and do not apply those adjustments a second time.

The experiment made zero API requests and used zero input tokens. Both local signals and cached
baseline replay cost US$0. The baseline's stored per-answer allocations total 1,201,942 input tokens
(about US$0.1202 at its configured rate), a historical cost rather than a new bill or a measured
saving. Relationship calculation needs no model call when collection evidence changes; full
replacement savings cannot be claimed until a combined approach is validated.

This demonstrates useful bootstrap evidence without reviews or candidate genre metadata. It does
not show that any single signal is a better taste ranker: current-model agreement is not ground
truth. Keep contextual bootstrap available for sparse or novel relationships; reviews may refine
local weights later but are not a prerequisite for recommendations. Live scoring and review paths
remain unchanged. Private per-track evidence, scores, complete rankings and the copy are under
`.local/relationship-experiment-20261019/`.


### Compact hybrid experiment — 19 October 2026

The retired compact-hybrid runner defaulted to offline operation; explicit opt-in enabled bounded
calls against an exclusively created database copy. No production adapter imported it.
The full collection contributes separate producer/remixer/DJ aggregates and candidate overlap
features. Eight versus 32 examples and session/addition half-lives of 4/15 versus 16/60 form a
four-arm comparison. Local logistic corrections start at zero around the cached model fit and
train only when three positive and three negative training labels are available. Held-out labels
are excluded, as are labelled recordings from collection context; explicit preferences act once.

On a fixed sample of 99 eligible tracks plus one reviewed-up track, the current model assessed 86
eligible tracks for 125,187 measured input tokens. The first compact formulation repeated
relationship summaries per question, using 125,674–129,152 tokens and assessing 77–80 tracks.
A second comparison on the same frozen data removed duplicate role summaries: tokens fell to
105,644–109,106 (13–16% savings), but only 57–64 tracks remained assessable. It retained 19–24
of the original sample top 30. Conditional rank correlations are also reported, but cannot offset
lost coverage. One positive and no negative reviews cannot establish ranking quality; no real
review-based corrections were trained. Dismissals were not treated as dislikes.

All 417 recordings and 425 role aggregate rows remained represented. Ten paid calls across the
two experiments used 1,189,390 input tokens (about US$0.11894). Unchanged replays and review paths
use no API calls. Live scoring is unchanged. Do not promote this prototype: direct candidate-role
support needs a more economical representation before further context compression. Role rows
still grow with distinct people, so bounded examples alone do not solve large-library scaling.
Private reports, exact compact contexts and copies are in `.local/hybrid-experiment-20261019/`
and `.local/hybrid-lean-experiment-20261019/`, with a readable summary in the latter directory.


### Focused lossless deduplication — 19 October 2026

The retired deduplication runner prepared one isolated experiment, with paid calls requiring
explicit opt-in. A fresh database copy supplied 100 seeded
candidates and the unchanged full 417-recording taste context. Nineteen long evidence lines shared
by distinct tracks were interned in an exact-string lookup table. Round-trip checks reconstructed
every original question instruction; neither evidence nor rubric was removed or summarised.

The current request used 125,075 input tokens and assessed 87/100 candidates. The deduplicated
request used 121,252 tokens (3.06% less) and assessed 85/100: four lost coverage and two gained it.
Among 83 jointly assessed tracks, mean absolute fit change was 0.0581 and maximum 0.275 on the
normalised scale. Reverse question order reproduced all deduplicated answers exactly. Three paid
requests totalled 367,579 input tokens, about US$0.036758 at the configured rate.

Do not adopt: small token savings do not justify score shifts, reduced coverage or cache coupling
to batch membership. No further variants were tried. Live scoring, batching settings, caches and
review behaviour were not changed. Exact requests, hashes, answers, the copy and a readable summary
are in `.local/dedup-experiment-20261019/`. This closes the focused deduplication experiment; it does
not establish a recommendation-quality gain or change the rollout requirements.


### Owner-requested short-instruction check — 19 October 2026

After cleanup, the owner requested a focused comparison starting with “Should this song be
recommended?”. Private one-off scripts under `.local/short-instructions-20261019/` used a fresh
SQLite copy, preserving all 417 collection recordings, separate roles and exact candidate evidence.
No experimental modules were reintroduced to production packages.

The score question was “Should this song be recommended to this owner, based on the supplied taste
and evidence?” with concise descriptions under the same five score labels. Shortening both score
and adequacy questions reduced input tokens from 125,075 to 97,805 (21.80%), but assessable tracks
fell from 87 to 50 out of 100. Reversing question order reproduced every answer.

A control restored the original adequacy question while keeping the simple score and short rubric.
It used 107,640 tokens (13.94% less), with all baseline adequacy answers identical and coverage
unchanged at 87/100. Mean absolute normalised fit change was 0.16994, mostly upward (signed mean
+0.16908), and maximum change was 0.375. Twenty-three baseline top-30 fit picks remained. These
are fit rankings before local adjustments/exploration. Changed scores do not establish preference
quality; one up review and no down reviews cannot validate that. The controlled arm was not
separately reverse-order tested. Shared role facts remained separate, but behavioural role
isolation under the short wording still needs validation before any adoption.

Four requests totalled 428,325 input tokens (about US$0.0428325). Live scoring, settings, caches and
review behaviour were unchanged. Exact requests, results, scripts and the database copy remain
private in the above directory; `summary.md` gives the full comparison. This is a promising cost
result with unchanged coverage, not a rollout decision or a claim of better recommendations.

# Collection outcomes and evaluation

These are prospective observations, independent of labels, scoring and repetition policy.
Schema 16 creates empty observation tables. Migration never infers old purchases, displays,
reviews or successful finds from current ownership. Existing crates remain factual generation
records. No new observation is a learner input; explicit resolved reviews remain its authority.

## Collection chronology

A discovery observation freezes a raw track ID, shared identity, source tracklist, run (when
present), time and whether the logical recording was unowned at first observation. This time
is ingestion time, never the source set's performance date. A collection outcome freezes the
first observed copy per raw ID and collection, its earliest reliable collection date, all raw
copy dates in the frozen identity evidence, optional
discovery association and run. Reports deduplicate equivalent recordings; raw IDs stay intact.

The first successful read of each collection is a baseline, including after an observed disable
and re-enable. Repeated reads, multiple copies, later metadata changes and removal/reappearance
do not create new purchases. Failed reads add no collection observation and preserve copies.
Each successful collection commits its own observations and copies, including in a partial sync.
Identity repair writes no outcomes. Existing owned aliases and prior collection observations
prevent a second adoption. Ambiguous identity never automatically qualifies. Multiple copies use their earliest reliable
date; any unknown copy date prevents automatic adoption unless an earlier known date already
proves pre-existing ownership. Later copies revealing earlier ownership explicitly contradict
the original adoption qualification in history and exclude it from adoption totals.

`observed_adoption` requires an already baselined collection, a previously unowned discovery,
no previously observed owned equivalent, and a valid later collection date no later than the
observation. Day-only dates cannot order same-day discovery and addition; those are
`same_day_unknown`. A timezone-aware timestamp can establish same-day ordering. Missing,
invalid/coarse and timezone-less timestamps stay uncertain; dates before discovery and future
dates have separate classifications. The raw date is always retained. This is an observed
collection addition consistent with discovery, never proof of purchase or causal attribution.
An unobserved configuration toggle or acquisition between syncs cannot be reconstructed.

## Recommendation stages

- **Generated:** existing immutable crate membership, with its original creation time and slot.
- **Delivered:** CLI output successfully written, MCP queue/crate tool result prepared for its
  caller, or a web list request explicitly carrying `X-Presentation-Session`. Ordinary service
  calls and API GETs without that header, background enrichment and run polling add no receipt.
- **Displayed:** an authenticated web client reports a row at least 50% visible while the
  document is visible. This measures a display opportunity, never attention, playback or listening.

A browser tab session survives reloads. A hash of that session and crate
identifies its presentation; retries, reordering and rerenders reuse it. Newly delivered tracks
are added to the same presentation, retaining the first observed slot for each ID. Display is
unique per presentation/raw ID. Logical metrics count equivalent
IDs once per cohort regardless of presentation count. CLI pipes and MCP responses establish
only delivery to a process; their eventual owner display is unknown. MCP transport retries can
create delivery receipts, but cannot increase logical-track denominators. The display action
validates the web presentation and every delivered ID atomically; it cannot create new delivery.

## Successful finds

An explicit thumbs-up, or an exact-current-input cached fit meeting the existing
`search_target_good_fit` threshold during queue/requested-crate assessment, freezes its basis.
The observation needs an unowned first discovery and unambiguous, non-conflicting identity.
For each source it records that source's first counted set, frozen source metadata, identity,
observation/run, review-history ID or fit input hash/value/model/threshold. Repeated observation
of the same basis is idempotent. Later review changes, ownership and copy removal cannot erase it.
History exposes the current logical review/conflicts and whether the original review or exact
assessment input has since been superseded. Fit inspection is cache-only and never re-judges.
This history is available to future search selection work; today's yield and ranking still use
their existing policy. A historical success is neither current eligibility nor a training label.

## Evaluation denominators

`model eval` adds `outcomes` without changing existing signal/LOO AUC, fit coverage or training.
Cohorts include stage, regular/requested kind, top/exploration/requested slot and delivery surface.
Within each cohort a logical recording counts once, at its earliest observed time. `all` is the
union, not the sum of overlapping cohorts. Current unambiguous explicit reviews provide up,
down and dismiss counts; absent/cleared/conflicting reviews are **unknown**, never dislikes.
`up_rate_reviewed = up / reviewed`, null with no reviewed examples. Review timing is visible in
history; this descriptive rate is not a causal or time-split experiment.

The adoption window runs from first cohort observation through the end of calendar day 90.
A day-level collection date must be on a later day; a precise timestamp must be after the
observation. The window is mature only after day 90 and a successful collection check beyond
its end for every tracked collection, with no observed inactive collection or newer baseline.
Ambiguous identity and unresolved collection-date/baseline uncertainty are excluded from the
mature denominator, unless an unambiguous dated adoption already establishes the outcome.
`adoption_unknown` reports these exclusions. `adoption_rate_90_days` is the count of observed
adoptions within that window divided by mature observable logical tracks, otherwise null.
Immature/missing follow-up is not a negative. Cohort overlap must never be summed. Current
identity regrouping can change descriptive totals; frozen identities remain in history.

## Future comparisons

Before a discovery/repetition comparison, register the two policies, assignment method,
start/end dates and the primary stage/metric. Keep regular/requested and top/exploration
separate, use the same 90-day window, and report missing follow-up and confidence intervals.
A useful initial review study target is at least 30 explicit reviews per arm, including at least
10 ups and 10 downs/dismissals; an adoption comparison should have at least 30 observable,
mature logical tracks per arm. Smaller samples remain descriptive and cannot establish a lift.
These are proposed study entry criteria, not shipping gates or queue rules. No improvement
claim is made here. Judged search selection and exact recommendation replay remain separate
plans; any weighting, repetition or expiry change needs its own proposal and evidence.

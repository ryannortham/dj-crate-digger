# Search selection

Search planning is local and deterministic. `discovery/search_plan.py` orders collection
support plus one explicit DJ preference adjustment. Candidates are collection credits and
positive DJ preferences. Blocks, individual search cooldowns, exploration and search limits apply.
Fetched sets and model predictions do not supply candidates or scores.

Exploration slots choose collection credits outside the ordinary top picks first. Within that
pool, weaker collection support comes first, with positive DJ feedback encouraging a search and
negative feedback discouraging it. Indirect original credits on owned remixes can be explored too.
If there are too few alternatives, the remaining collection credits fill the slots without
duplicates. The share is rounded down over the planned slots: 10% of ten searches reserves one
exploration slot. Cooldowns rotate the available population between digs.

Collection support uses distinct owned recordings, plays, ratings and addition dates. Owned
remixes support their credited makers; original credits on someone else's remix remain eligible
for exploration without receiving fabricated production support. Source-only people require a
positive DJ preference or manual addition. Producer, remixer and DJ preferences remain separate.

New dig and Artists use this local scoring without paid calls. `sync --prepare-only` updates the collection
and returns a local plan; `tracklists fetch --prepare-only` uses stored collection data. Neither
searches sources, ranks tracks or calls a judge. Explicit artist lists retain supplied order,
skip selection and feeds, and cannot be combined with preparation.

The Artists directory ranks artists by the same collection support plus DJ preference score.
Cooldowns do not change this ranking; their indicators remain visible. Exploration slots and
search limits apply only to dig selection. Artists outside automatic selection (including blocks)
follow alphabetically. Filtering and pagination preserve that order. Producer and remixer
directory views keep their evidence ordering.

The Decisions-based person assessor, evidence payloads, cached selector answers and search-guidance
setting have been removed. Migration 20 deletes those answers and the setting while retaining song
judgements, reviews, preferences and factual search history. Historical run receipts retain spend
and results as records of past operations; they are never inputs to current selection.

Decisions continues to assess songs. This change removes person assessment only; it does not
introduce learned selector affinity or claim improved discovery quality.

## Prepared digs

`digs prepare` uses this same local ordering, then searches and downloads sets into a separate
pending cache. It does not import tracks or call the judge. Automatic empty results are omitted
from the screen. A manual addition with no sets shows “No new sets” until the next visit or
pull-to-refresh. Filling the draft releases empty cards but retains search history and the
source's empty-result cooldown. `digs show` is cache-only.
Opening On Deck, reloading it or pulling down at the top fills vacant automatic batch slots up to
`fetch.max_search_targets` (14 by default). Existing cards stay in place: deferred reserves are
reused first, then the next eligible people from the local plan are appended. Each visit makes
at most one automatic preparation request. Polling does not keep retrying an exhausted plan. A full saved
batch needs no new preparation. History alone does not start searches.
Queued work continues through the Runner. Failed and blocked rows stay unchanged until an
explicit Retry or `digs prepare --refresh`; filling other slots does not requeue them. Removed
people remain excluded, and new candidates still respect blocks and individual cooldowns.

The draft and full set contents persist in SQLite. Search results are fresh for 24 hours by
default; prepared contents remain until used and are reused on discovery refresh. Known imported
source URLs are filtered on every read. Manual additions override individual cooldowns. A source
challenge stops the current attempt without a timed pause; Retry and Refresh can search again
immediately. Searches and source-browser work run through the single Runner.
Successful searches record the ordinary per-source check; failures do not record an empty check.
Skip has its own per-source deadline and does not overwrite the search outcome.

1001tracklists search results must credit the requested person as a DJ; a name mentioned only
in a venue or event does not count. Browser read timeouts get one retry with a short delay.
Incomplete search pages and set pages whose tracks fail to load remain failures, rather than
becoming cached empty searches. Verification challenges get a bounded automatic wait, then
stop the source as blocked if unresolved. Explicit overuse restrictions stop immediately.

Selector up/down writes one explicit DJ preference adjustment; skip applies its separate cooldown.
Down/skip excludes that selector's pending sets. Clear restores the previous state without undoing
newer preference changes made elsewhere. In-flight searches update only search data, preserving
selection edits. `digs start` freezes the included ready URLs immediately, without waiting for the
remaining selectors. The current source request finishes before import starts; newly arriving
sets stay in the draft for a later dig. Import deduplicates shared sets, then refreshes the model
and current recommendations without searching sources again. Imported digs remain retryable if
assessment fails. Successful completion removes the consumed selectors and retains unfinished
selectors and skipped cached contents for later.

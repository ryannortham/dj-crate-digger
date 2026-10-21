# Search selection

Search planning is local and deterministic. `discovery/search_plan.py` orders collection
support plus one explicit DJ preference adjustment. Candidates are collection credits and
positive DJ preferences. Blocks, source cooldowns/backoff, exploration and search limits apply.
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

New dig and People read this plan without paid calls. `sync --prepare-only` updates the collection
and returns a local plan; `tracklists fetch --prepare-only` uses stored collection data. Neither
searches sources, ranks tracks or calls a judge. Explicit artist lists retain supplied order,
skip selection and feeds, and cannot be combined with preparation.

The Decisions-based person assessor, evidence payloads, cached selector answers and search-guidance
setting have been removed. Migration 20 deletes those answers and the setting while retaining song
judgements, reviews, preferences and factual search history. Historical run receipts retain spend
and results as records of past operations; they are never inputs to current selection.

Decisions continues to assess songs. This change removes person assessment only; it does not
introduce learned selector affinity or claim improved discovery quality.

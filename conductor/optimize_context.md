# Plan: Optimize Curation Context Efficiency

## Objective
Reduce noise in the `CandidatePayload` sent to the curation agent by removing redundant or low-signal data while ensuring the agent still has sufficient context to perform accurate curation based on the system prompt.

## Analysis
- **System Prompt Requirements:**
    - `set_count` (used for popularity bell curve)
    - `selectors` (used for popularity bell curve)
    - `artist_priority_score` (used for collection affinity)
    - Remix/Editor info (matched remixers - used for affinity)
    - Artist/Title (core identification)
- **Current Payload Fields (`CandidatePayload`):**
    - `candidate_id`: ID (needed for pipeline)
    - `artist`, `title`: Essential
    - `canonical_key`: Internal (is this needed by the agent? likely not)
    - `discovery_count`: Frequency (is this redundant with `set_count`?)
    - `recent_contexts`: Contains detailed per-source info (high noise)
    - `set_count`: Essential
    - `selectors`: Essential
    - `tracklist_titles`: Potentially redundant if limited to `set_count` and `selectors` are enough.
    - `genres`: Are these used in the prompt? No.
    - `matched_remixers`: Essential
    - `artist_priority_score`: Essential

## Proposed Changes
1.  **Refine `CandidatePayload` definition:**
    - Remove `canonical_key` if not used by the agent.
    - Remove `genres` if not used by the prompt.
    - Remove `discovery_count` if `set_count` is the primary popularity metric.
    - Aggressively summarize or remove `recent_contexts`. It contains: `tracklist_title`, `recorded_at` (null), `genres` (empty), `cue` (empty). This is extremely noisy.
2.  **Update `pipeline.py` construction logic:** Update the construction of `CandidatePayload` to match the refined schema.
3.  **Verify & Test:** Ensure the updated payload still provides enough information for the curation agent to fulfill its requirements. Verify that `context-preview` still works.

## Verification
- Run `context-preview` and inspect the output to ensure it's cleaner.
- Run existing curation tests to ensure no regressions in decision-making logic (using `tests/test_curation.py`).
- Potential: Create a mock test to verify the content of the payload passed to the agent.

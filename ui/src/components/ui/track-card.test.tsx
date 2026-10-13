import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { TrackCard, type TrackItem } from "./track-card";

const item: TrackItem = {
  id: 7,
  artist: "Evidence Artist",
  title: "Evidence Track",
  score: 78,
  sets: 1,
  parsed_artists: [],
  parsed_tracklists: [],
  reason: "Candidate evidence supports review.",
  recommendation: {
    policy_version: "evidence_grounded_scorer_v1",
    score: 78,
    recommendation_score_cutoff: 65,
    approved: true,
    rank: 1,
    reason: "Candidate identity and source-set evidence support review.",
    musical_judgment: "Model judgment: likely useful in a DJ set.",
    evidence_ids: ["source-set:42"],
  },
  scorecard: {
    schema_version: "candidate-evidence-packet-v1",
    policy_version: "evidence_grounded_scorer_v1",
    metadata: {
      genres: { value: [], availability: { status: "unavailable", reason: "No genre." } },
      bpm: { value: null, availability: { status: "unavailable", reason: "No BPM." } },
    },
    selector_evidence: {
      selectors: [{ name: "Example Selector", state: "promising", score: 45, preference: "more" }],
    },
    circulation: { distinct_sets: 1, distinct_selectors: 1, verified_selectors: 0, band: "emerging" },
    taste_intent: {
      exposure_preference: {
        posture: "selective",
        instruction: "Prefer less circulated tracks only when genuine overexposure exists.",
      },
    },
  },
};

describe("TrackCard evidence-grounded diagnostics", () => {
  it("shows score-derived queue facts and grounded evidence without alignment lanes", () => {
    render(<TrackCard item={item} index={0} readOnly />);

    fireEvent.click(screen.getByRole("button", { name: "Show Details" }));

    expect(screen.getByText(/Score 78\/100 · cutoff 65 ·/)).toBeInTheDocument();
    expect(screen.getByText(/Example Selector: promising 45, more/)).toBeInTheDocument();
    expect(screen.getByText(/Cited evidence: source-set:42/)).toBeInTheDocument();
    expect(screen.getByText(/genres, bpm/)).toBeInTheDocument();
    expect(screen.queryByText(/baseline|modifier|lane/i)).not.toBeInTheDocument();
  });
});

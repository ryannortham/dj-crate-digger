import {
  cleanup,
  fireEvent,
  render as renderUI,
  screen,
} from "@testing-library/react";
import type { ReactNode } from "react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { afterEach, expect, it } from "vitest";
import { RunTrace, traceStages } from "./run-trace";
import type { Run } from "@/lib/types";

afterEach(cleanup);

function render(ui: ReactNode) {
  return renderUI(ui, { wrapper: TooltipProvider });
}

it("exposes assessment reuse, provider budgets and individual failures in diagnostic traces", () => {
  const next: Run = {
    id: 1,
    kind: "digs-start",
    status: "done",
    progress: {
      version: 1,
      sequence: 5,
      state: "done",
      stages: [
        {
          id: "recommendations",
          name: "Update recommendations",
          status: "done",
          tracks: 12,
          retained: 9,
          withheld: 2,
          deferred: 1,
          refresh: { new: 4, existing: 10, refreshed: 12, failed: 2 },
        },
        {
          id: "enrichment:catalogue",
          name: "Update track links and artwork - Catalogue",
          status: "done",
        },
      ],
    },
    result: {
      enrichment: {
        providers: {
          catalogue: {
            used: 8,
            budget: 10,
            tracks: {
              matched: 3,
              missed: 2,
              failed: 1,
              deferred: 4,
              outcomes: [
                {
                  track_id: 42,
                  outcome: "failed",
                  error: "ParserError: invalid model response",
                  preserved_link: true,
                },
              ],
            },
          },
        },
      },
    },
  };
  render(<RunTrace run={next} diagnostics />);
  fireEvent.click(
    screen.getByRole("button", { name: "Updated recommendations" }),
  );
  expect(
    screen.getByText("Retained assessments:").parentElement,
  ).toHaveTextContent("9");
  expect(screen.getByText("Deferred tracks:").parentElement).toHaveTextContent(
    "1",
  );
  fireEvent.click(
    screen.getByRole("button", {
      name: "Updated track links and artwork - Catalogue",
    }),
  );
  expect(
    screen.getByText("Requests used:").nextElementSibling,
  ).toHaveTextContent("8");
  expect(screen.getByText("Budget:").nextElementSibling).toHaveTextContent(
    "10",
  );
  const links = screen.getByLabelText("Listening links");
  expect(
    Array.from(links.querySelectorAll("div"), (row) => [
      row.querySelector("dt")?.textContent,
      row.querySelector("dd")?.textContent,
    ]),
  ).toEqual([
    ["Matched", "3"],
    ["Missed", "2"],
    ["Failed", "1"],
    ["Deferred", "4"],
  ]);
  expect(
    screen.getByText("Track #42 · failed · existing link preserved"),
  ).toBeVisible();
  expect(screen.getByText("ParserError: invalid model response")).toBeVisible();
  expect(screen.queryByText(/No item details/)).not.toBeInTheDocument();
  expect(screen.queryByText("0 track links found")).not.toBeInTheDocument();
});

it("shows a compact genre summary and expands the track-only breakdown", () => {
  const next: Run = {
    id: 2,
    kind: "digs-start",
    status: "done",
    progress: {
      version: 1,
      sequence: 5,
      state: "done",
      stages: [
        {
          id: "genres",
          name: "Categorise track genres",
          status: "done",
          assigned: 24,
          withheld: 1,
          resolved_locally: 18,
          model_cached: 4,
          model_fresh: 3,
          model_failed: 0,
        },
      ],
    },
  };
  render(<RunTrace run={next} />);
  expect(screen.getByText("Genres: 24 assigned · 1 left blank")).toBeVisible();
  const button = screen.getByRole("button", {
    name: "Categorised track genres",
  });
  expect(button).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(button);
  for (const [label, value] of [
    ["Resolved locally", "18"],
    ["Reused model answers", "4"],
    ["Fresh model answers", "3"],
    ["Below confidence cutoff", "1"],
  ]) {
    const term = screen.getByText(`${label}:`);
    expect(term).toBeVisible();
    expect(term.parentElement).toHaveTextContent(value);
  }
  expect(screen.queryByText("Failures:")).not.toBeInTheDocument();
  expect(
    screen.queryByText(/vocabulary|tokens|No item details/),
  ).not.toBeInTheDocument();
});

const run: Run = {
  id: 1,
  kind: "digs-start",
  status: "running",
  progress: {
    version: 1,
    sequence: 5,
    state: "running",
    stages: [
      {
        id: "collection",
        name: "Update your collection",
        status: "done",
        tracks: 1234,
      },
      {
        id: "recommendations",
        name: "Update recommendations",
        status: "running",
        done: 200,
        total: 620,
        unit: "tracks",
        scope: "candidates",
      },
      {
        id: "enrichment",
        name: "Find listening links and artwork",
        status: "pending",
      },
    ],
  },
};

it("keeps completed stages, factual counters, and a user's collapsed row across updates", () => {
  const view = render(<RunTrace run={run} />);
  expect(screen.getByText("1,234 tracks owned")).toBeVisible();
  const trigger = screen.getByRole("button", {
    name: "Updating recommendations",
  });
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(trigger);
  fireEvent.click(trigger);
  trigger.focus();
  const next = structuredClone(run);
  next.progress!.stages[1].done = 400;
  view.rerender(<RunTrace run={next} />);
  expect(trigger).toHaveFocus();
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByText("0 recommendations available")).toBeVisible();
});

it("shows successful counts and genuine failures without assessment or deferred notices", () => {
  const done = structuredClone(run);
  done.status = "done";
  done.progress!.stages[1] = {
    ...done.progress!.stages[1],
    status: "done",
    tracks: 150,
    withheld: 2,
  };
  done.progress!.stages[2] = {
    ...done.progress!.stages[2],
    status: "done",
    warning: "1 lookup failed; 3 deferred.",
  };
  render(<RunTrace run={done} />);
  expect(screen.getByText("150 recommendations available")).toBeVisible();
  expect(
    screen.queryByText("2 tracks await complete assessments."),
  ).not.toBeInTheDocument();
  expect(screen.getByText("1 lookup failed.")).toBeVisible();
});

it("keeps pending assessment counts and the affected track visible on successful digs", () => {
  const next = structuredClone(run);
  next.status = "done";
  next.progress!.state = "done";
  next.progress!.stages[1] = {
    ...next.progress!.stages[1],
    status: "done",
    tracks: 723,
    refresh: { new: 225, existing: 500, refreshed: 724, failed: 1 },
    warning:
      "No usable answer after one retry: Jast — The Bassline. Earlier assessment kept.",
  };
  render(<RunTrace run={next} />);
  expect(screen.getByText("723 recommendations available")).toBeVisible();
  expect(
    screen.getByText("724 assessments refreshed · 1 pending"),
  ).toBeVisible();
  expect(screen.getByText(/Jast — The Bassline/)).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Updated recommendations" }),
  ).toBeVisible();
  expect(
    screen.queryByText("Failed to update recommendations"),
  ).not.toBeInTheDocument();
});

it("names failures and skipped stages explicitly", () => {
  const failed = structuredClone(run);
  failed.status = "failed";
  failed.progress!.stages[1].status = "failed";
  failed.progress!.stages[1].error = "Catalogue connection unavailable";
  failed.progress!.stages[2].status = "skipped";
  render(<RunTrace run={failed} />);
  expect(
    screen.getByRole("button", { name: "Failed to update recommendations" }),
  ).toHaveAttribute("aria-expanded", "true");
  expect(screen.queryByText("Catalogue connection unavailable")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Technical details" }));
  expect(screen.getByText("Catalogue connection unavailable")).toBeVisible();
  expect(
    screen.getByRole("button", {
      name: "Find listening links and artwork: skipped",
    }),
  ).toBeVisible();
});

it("hides assessment bookkeeping and zero-failure/deferred warnings", () => {
  const next = structuredClone(run);
  next.progress!.stages[1] = {
    ...next.progress!.stages[1],
    refresh: { new: 32, existing: 500, refreshed: 530, failed: 2 },
    withheld: 12,
    deferred: 10,
    warning: "2,902 tracks use retained assessments.",
  };
  next.progress!.stages[2].warning = "0 lookups failed; 3662 deferred.";
  render(<RunTrace run={next} />);
  expect(
    screen.queryByText(
      /retained|deferred|refresh budget|assessed successfully/i,
    ),
  ).not.toBeInTheDocument();
});

it("shows processed items and phase counts when a completed stage is expanded", () => {
  const detailed = structuredClone(run);
  detailed.progress!.stages[0].activity = [
    {
      sequence: 2,
      elapsed: 1,
      event: "collection_reading",
      detail: "Reading your Library collection",
    },
    {
      sequence: 3,
      elapsed: 4,
      event: "collection_read",
      detail: "Library: 1,234 tracks read",
    },
  ];
  detailed.progress!.stages[0].activity_count = 25;
  render(<RunTrace run={detailed} />);
  fireEvent.click(screen.getByRole("button", { name: "Imported collection" }));
  expect(
    screen.getByRole("list", { name: "Update your collection activity" }),
  ).toBeVisible();
  expect(screen.getByText("Reading your Library collection")).toBeVisible();
  expect(screen.getByText("Library: 1,234 tracks read")).toBeVisible();
  expect(screen.getByText("+4s")).toBeVisible();
  expect(screen.getByText("Latest 2 of 25 updates")).toBeVisible();
  expect(
    screen.queryByText("This stage has finished."),
  ).not.toBeInTheDocument();
});

it("shows a combined provider row with separate link, track image and artist image counts", () => {
  const next = structuredClone(run);
  next.progress!.stages = [
    {
      id: "enrichment:catalogue",
      name: "Update track links and artwork - Catalogue",
      status: "done",
      track_links: 12,
      track_images: 7,
      artist_images: 3,
      warning: "0 lookups failed; 50 deferred.",
    },
  ];
  render(<RunTrace run={next} />);
  expect(
    screen.getByRole("button", {
      name: "Updated track links and artwork - Catalogue",
    }),
  ).toBeVisible();
  for (const line of [
    "12 track links found",
    "7 track images found",
    "3 artist images found",
  ])
    expect(screen.getByText(line)).toBeVisible();
  expect(screen.queryByText(/deferred|failed/)).not.toBeInTheDocument();
});

it("combines earlier separate provider stages and preserves their errors", () => {
  const next = structuredClone(run);
  next.progress!.stages = [
    {
      id: "enrichment:catalogue:links",
      name: "Check Catalogue listening links",
      status: "done",
      started_elapsed: 1,
      finished_elapsed: 2,
    },
    {
      id: "enrichment:catalogue:artwork",
      name: "Check Catalogue artwork",
      status: "failed",
      started_elapsed: 2,
      finished_elapsed: 4,
      error: "Connection unavailable",
    },
  ];
  const [stage] = traceStages(next);
  expect(stage).toMatchObject({
    id: "enrichment:catalogue",
    status: "failed",
    started_elapsed: 1,
    finished_elapsed: 4,
  });
  render(<RunTrace run={next} />);
  fireEvent.click(screen.getByRole("button", { name: "Technical details" }));
  expect(screen.getByText("Connection unavailable")).toBeVisible();
});

it("uses saved provider results for older generic enrichment traces without inventing image counts", () => {
  const next = structuredClone(run);
  next.progress!.stages = [
    {
      id: "enrichment",
      name: "Find listening links and artwork",
      status: "done",
    },
  ];
  next.result = {
    enrichment: {
      providers: {
        catalogue: {
          tracks: { label: "Catalogue", matched: 4, failed: 2 },
          people: { matched: 2 },
        },
      },
    },
  };
  render(<RunTrace run={next} />);
  expect(screen.getByText("4 track links found")).toBeVisible();
  expect(screen.getByText("2 lookups failed.")).toBeVisible();
  expect(screen.getByText("2 artist images found")).toBeVisible();
  expect(screen.queryByText(/track images found/)).not.toBeInTheDocument();
});

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { RunTrace } from "./run-trace";
import type { Run } from "@/lib/types";

afterEach(cleanup);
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
  expect(screen.getByText("1,234 owned tracks")).toBeVisible();
  const trigger = screen.getByRole("button", {
    name: "Updating recommendations",
  });
  expect(trigger).toHaveAttribute("aria-expanded", "true");
  fireEvent.click(trigger);
  trigger.focus();
  const next = structuredClone(run);
  next.progress!.stages[1].done = 400;
  view.rerender(<RunTrace run={next} />);
  expect(trigger).toHaveFocus();
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByText("400 of 620 tracks checked")).toBeVisible();
});

it("keeps optional warnings and withheld tracks visible after completion", () => {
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
  expect(screen.getByText("150 current recommendations")).toBeVisible();
  expect(
    screen.getByText("2 tracks await complete assessments."),
  ).toBeVisible();
  expect(screen.getByText("1 lookup failed; 3 deferred.")).toBeVisible();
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
  expect(screen.getByText("Catalogue connection unavailable")).toBeVisible();
  expect(
    screen.getByRole("button", {
      name: "Find listening links and artwork: skipped",
    }),
  ).toBeVisible();
});

it("distinguishes selected refresh work from tracks deferred by the budget", () => {
  const next = structuredClone(run);
  next.progress!.stages[1] = {
    ...next.progress!.stages[1],
    refresh: { new: 32, existing: 500, refreshed: 530, failed: 2 },
    withheld: 12,
    deferred: 10,
  };
  render(<RunTrace run={next} />);
  expect(
    screen.getByText(
      "32 new tracks · 500 existing tracks selected for refresh. 530 assessed successfully.",
    ),
  ).toBeVisible();
  expect(
    screen.getByText(
      "12 tracks have no usable assessment; 10 are outside this dig’s refresh budget.",
    ),
  ).toBeVisible();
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
  fireEvent.click(
    screen.getByRole("button", { name: "Updated your collection" }),
  );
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

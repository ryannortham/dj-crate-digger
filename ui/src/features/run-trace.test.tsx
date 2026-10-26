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

import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Toaster, toast } from "@/components/ui/toast";
import type { Run } from "@/lib/types";
import { runOutcome } from "@/lib/format";
import { DigProgressToast } from "./dig-progress-toast";

afterEach(() => {
  cleanup();
  toast.close();
  vi.restoreAllMocks();
});

const running: Run = {
  id: 7,
  kind: "digs-start",
  status: "running",
  progress: {
    version: 1,
    sequence: 1,
    state: "running",
    stages: [
      {
        id: "recommendations",
        name: "Updating recommendations",
        status: "running",
        done: 2,
        total: 10,
        unit: "tracks",
      },
    ],
  },
};

function view(run: Run, onDigScreen = false) {
  return (
    <>
      <Toaster />
      <DigProgressToast
        run={run}
        onDigScreen={onDigScreen}
        error=""
        connection="live"
      />
    </>
  );
}

it("shows one persistent progress toast away from the dig and hides it on return", async () => {
  const { rerender } = render(view(running, true));
  expect(screen.queryByText("Dig in progress")).not.toBeInTheDocument();
  const add = vi.spyOn(toast, "add");
  rerender(view(running, false));
  expect(await screen.findByText("Dig in progress")).toBeVisible();
  expect(screen.getByText("Updating recommendations (2/10)")).toBeVisible();
  expect(add).toHaveBeenCalledWith(
    expect.objectContaining({ timeout: 0, type: "loading" }),
  );
  const updated = {
    ...running,
    progress: {
      ...running.progress!,
      stages: [{ ...running.progress!.stages[0], done: 6 }],
    },
  };
  rerender(view(updated, false));
  expect(
    await screen.findByText("Updating recommendations (6/10)"),
  ).toBeVisible();
  expect(add).toHaveBeenCalledOnce();
  expect(
    screen.queryByRole("button", { name: "View dig" }),
  ).not.toBeInTheDocument();
  rerender(view(updated, true));
  await waitFor(() =>
    expect(screen.queryByText("Dig in progress")).not.toBeInTheDocument(),
  );
});

it.each(["done", "blocked", "failed"] as const)(
  "updates the same toast when a dig ends %s",
  async (status) => {
    const { rerender } = render(view(running));
    await screen.findByText("Dig in progress");
    const update = vi.spyOn(toast, "update");
    const finished = { ...running, status };
    rerender(view(finished));
    expect(
      await screen.findByText(runOutcome(finished).replace(/\s+/g, " "), {
        selector: '[data-slot="toast-title"]',
      }),
    ).toBeVisible();
    expect(update).toHaveBeenCalledWith(
      expect.any(String),
      expect.objectContaining({
        timeout: status === "done" ? 5000 : 0,
        type: status === "done" ? "success" : "error",
      }),
    );
    expect(screen.queryByText("Dig in progress")).not.toBeInTheDocument();
  },
);

it("does not announce historical completions or background set preparation", () => {
  const { rerender } = render(view({ ...running, status: "done" }));
  expect(
    screen.queryByRole("button", { name: "View dig" }),
  ).not.toBeInTheDocument();
  rerender(view({ ...running, kind: "digs-prepare" }));
  expect(screen.queryByText("Dig in progress")).not.toBeInTheDocument();
});

it("announces a new dig failure on On Deck without replaying historical failures", async () => {
  const { rerender } = render(view(running, true));
  expect(screen.queryByText("Dig in progress")).not.toBeInTheDocument();
  const finished = { ...running, status: "failed" as const };
  rerender(view(finished, true));
  expect(
    await screen.findByText(runOutcome(finished).replace(/\s+/g, " "), {
      selector: '[data-slot="toast-title"]',
    }),
  ).toBeVisible();
  expect(
    document.querySelectorAll('[data-slot="toast"][data-type="error"]'),
  ).toHaveLength(1);
});

import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { queryClient } from "@/lib/api";
import { Activity } from "./activity";
import { RunsProvider } from "./runs";
import { downloadRun, type DownloadJob } from "./downloads-state";
import { RunTrace } from "./run-trace";

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.unstubAllGlobals();
});

const audio = {
  size: 8100000,
  duration: 201,
  codec_name: "aac",
  sample_rate: "44100",
};
const saved: DownloadJob = {
  id: "job",
  track_id: 42,
  provider: "tidal",
  external_id: "1",
  revision: 3,
  created_at: "2026-11-05T00:00:00Z",
  stage: "verify_import",
  status: "succeeded",
  detail: {
    stages: {
      download: { status: "done" },
      verify_download: { status: "done" },
      import: { status: "done" },
      verify_import: { status: "done" },
    },
    download: { provider: "tidal" },
    verify_download: audio,
    import: {
      path: "/music/Artist - Song.m4a",
      genre: { label: "Drum & Bass" },
    },
    verify_import: audio,
  },
};
const receipt = "Genre: Drum & Bass. Saved to /music/Artist - Song.m4a";

it("distinguishes a retried job's lifetime from its recorded stages", () => {
  const job = { ...saved, attempts: 2, finished_at: "2026-11-05T00:57:00Z" };
  const completed = (start: number, end: number) => ({
    status: "done" as const,
    started_at: `2026-11-05T00:56:${start}Z`,
    finished_at: `2026-11-05T00:56:${end}Z`,
  });
  const stages = {
    download: completed(50, 55),
    verify_download: completed(55, 56),
    import: completed(56, 57),
    verify_import: completed(57, 59),
  };
  const trace = (download: DownloadJob) => (
    <TooltipProvider>
      <RunTrace run={downloadRun(download)} />
    </TooltipProvider>
  );
  const { rerender } = render(trace({ ...job, detail: { stages } }));
  const total = "57m 0s total including queue time and 2 attempts.";
  expect(screen.getByText(`${total} 9s in recorded stages.`)).toBeVisible();
  rerender(trace(job));
  expect(screen.getByText(total)).toBeVisible();
});

it("expands all four completed download stages with the saved audio details", () => {
  render(
    <TooltipProvider>
      <RunTrace run={downloadRun(saved)} />
    </TooltipProvider>,
  );
  const trace = screen.getByLabelText("Download stages");
  for (const name of [
    "Downloaded",
    "Checked audio",
    "Imported and tagged",
    "Checked library file",
  ]) {
    fireEvent.click(within(trace).getByRole("button", { name }));
  }
  expect(trace).toHaveTextContent("Received audio from Tidal · 8.1 MB");
  expect(trace).toHaveTextContent("AAC · 44.1 kHz · 8.1 MB · 3:21");
  expect(trace).toHaveTextContent(receipt);
  expect(trace.querySelector("[data-genre-tag]")).toHaveTextContent(
    "Drum & Bass",
  );
  expect(trace).toHaveTextContent(
    "Saved file verified at the download location",
  );
  expect(trace).not.toHaveTextContent("No item details");
});

it.each(["succeeded", "running", "failed"] as const)(
  "opens a %s download in Activity without subscribing to run events",
  async (status) => {
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    const job = {
      ...saved,
      status,
      error: status === "failed" ? "Final verification failed" : undefined,
      detail: {
        import: saved.detail.import,
        stages: {
          import: { status: "done" },
          verify_import: { status: status === "running" ? "running" : "done" },
        },
      },
    };
    const run = {
      id: 5,
      kind: "downloads-add",
      status: status === "succeeded" ? "done" : status,
      started_at: saved.created_at,
      result: { label: "Maker — Liked Song", download: job },
    };
    const fetch = vi.fn(async (path: string) =>
      Response.json(
        path.startsWith("/api/runs/")
          ? run
          : path.startsWith("/api/runs")
            ? [run]
            : [],
      ),
    );
    vi.stubGlobal("fetch", fetch);
    render(
      <QueryClientProvider client={queryClient}>
        <TooltipProvider>
          <RunsProvider onComplete={vi.fn()}>
            <Activity onConnections={vi.fn()} />
          </RunsProvider>
        </TooltipProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Details for Download · Maker — Liked Song",
      }),
    );
    const trace = await screen.findByLabelText("Download stages");
    fireEvent.click(
      within(trace).getByRole("button", { name: "Imported and tagged" }),
    );
    expect(trace).toHaveTextContent(receipt);
    expect(trace.querySelector("[data-genre-tag]")).toHaveTextContent(
      "Drum & Bass",
    );
    if (status === "failed") {
      expect(
        within(trace).getByRole("button", {
          name: "Failed to check library file",
        }),
      ).toBeVisible();
      fireEvent.click(
        within(trace).getByRole("button", { name: "Technical details" }),
      );
      expect(trace).toHaveTextContent("Final verification failed");
    }
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      "/api/integrations",
      "/api/runs",
      "/api/runs/5",
    ]);
  },
);

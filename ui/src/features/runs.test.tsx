import { Toaster, toast } from "@/components/ui/toast";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RunProgress, RunsProvider, useRuns } from "./runs";

afterEach(() => {
  cleanup();
  toast.close();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
function Harness() {
  const runs = useRuns();
  return (
    <>
      <button onClick={() => void runs.start("sync")}>Dig</button>
      <output>{runs.busy ? "Busy" : "Idle"}</output>
      <RunProgress openActivity={() => {}} />
    </>
  );
}
function mount(onComplete = vi.fn()) {
  return render(
    <>
      <Toaster />
      <RunsProvider onComplete={onComplete}>
        <Harness />
      </RunsProvider>
    </>,
  );
}
it("submits a task exactly once", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValue(new Response('{"id":1,"kind":"sync","status":"done"}'));
  vi.stubGlobal("fetch", fetch);
  const complete = vi.fn();
  mount(complete);
  fireEvent.click(screen.getByText("Dig"));
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(1));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(JSON.parse(fetch.mock.calls[0][1]!.body as string)).toEqual({
    kind: "sync",
    params: {},
  });
});
it("blocks a second task while submission is pending", async () => {
  let resolve!: (response: Response) => void;
  const fetch = vi.fn(
    () =>
      new Promise<Response>((done) => {
        resolve = done;
      }),
  );
  vi.stubGlobal("fetch", fetch);
  mount();
  fireEvent.click(screen.getByText("Dig"));
  fireEvent.click(screen.getByText("Dig"));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(screen.getByText("Busy")).toBeVisible();
  await act(async () =>
    resolve(new Response('{"id":1,"kind":"sync","status":"done"}')),
  );
  expect(screen.getByText("Idle")).toBeVisible();
});
it("a polling failure keeps the lock and allows checking the same task", async () => {
  vi.useFakeTimers();
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(
      new Response('{"id":7,"kind":"sync","status":"running"}'),
    )
    .mockRejectedValueOnce(Error("offline"))
    .mockResolvedValueOnce(
      new Response('{"id":7,"kind":"sync","status":"done"}'),
    );
  vi.stubGlobal("fetch", fetch);
  mount();
  await act(async () => fireEvent.click(screen.getByText("Dig")));
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Busy")).toBeVisible();
  fireEvent.click(screen.getByText("Dig"));
  expect(fetch).toHaveBeenCalledTimes(2);
  await act(async () =>
    fireEvent.click(
      screen.getByRole("button", { name: "Retry", hidden: true }),
    ),
  );
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Idle")).toBeVisible();
  expect(fetch.mock.calls.map((call) => call[0])).toEqual([
    "/api/runs",
    "/api/runs/7",
    "/api/runs/7",
  ]);
});

it("reconnects from the latest streamed sequence, then falls back to polling", async () => {
  vi.useFakeTimers();
  const running = {
    id: 8,
    kind: "digs-start",
    status: "running",
    progress: { version: 1, sequence: 1, state: "running", stages: [] },
  };
  const update = { ...running, progress: { ...running.progress, sequence: 4 } };
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(new Response(JSON.stringify(running)))
    .mockResolvedValueOnce(
      new Response(
        `id: 4\nevent: progress\ndata: ${JSON.stringify({ run: update, reset: false })}\n\n`,
        { headers: { "Content-Type": "text/event-stream" } },
      ),
    )
    .mockResolvedValueOnce(new Response(JSON.stringify(update)))
    .mockRejectedValueOnce(Error("connection lost"))
    .mockResolvedValueOnce(
      new Response(JSON.stringify({ ...update, status: "done" })),
    );
  vi.stubGlobal("fetch", fetch);
  const complete = vi.fn();
  mount(complete);
  await act(async () => fireEvent.click(screen.getByText("Dig")));
  expect(
    screen.getByText("Reconnecting to progress… Your dig continues."),
  ).toBeVisible();
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(
    screen.getByText("Live updates unavailable. Checking progress regularly."),
  ).toBeVisible();
  expect(screen.getByText("Busy")).toBeVisible();
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Idle")).toBeVisible();
  expect(complete).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls.map((call) => call[0])).toEqual([
    "/api/runs",
    "/api/runs/8/events?after=1",
    "/api/runs/8",
    "/api/runs/8/events?after=4",
    "/api/runs/8",
  ]);
});

it("keeps unrelated artwork tasks out of the dig panel", async () => {
  function DigPanel() {
    const runs = useRuns();
    return (
      <>
        <button onClick={() => void runs.start("artwork-enrich")}>
          Artwork
        </button>
        <RunProgress digOnly openActivity={() => {}} />
      </>
    );
  }
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof window.fetch>()
      .mockResolvedValue(
        new Response('{"id":1,"kind":"artwork-enrich","status":"done"}'),
      ),
  );
  render(
    <RunsProvider onComplete={vi.fn()}>
      <DigPanel />
    </RunsProvider>,
  );
  await act(async () => fireEvent.click(screen.getByText("Artwork")));
  expect(screen.queryByText("Load artwork complete.")).not.toBeInTheDocument();
});

it("shows task request errors in an error toast", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(Error("Connection lost")));
  mount();
  await act(async () => fireEvent.click(screen.getByText("Dig")));
  expect(screen.getByRole("alertdialog", { hidden: true })).toHaveTextContent(
    "Connection lost",
  );
  expect(
    screen.queryByRole("button", { name: "Dismiss" }),
  ).not.toBeInTheDocument();
});

it("keeps task completion in the panel without a dismissal timer", async () => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof window.fetch>()
      .mockResolvedValue(
        new Response('{"id":1,"kind":"sync","status":"done"}'),
      ),
  );
  mount();
  await act(async () => fireEvent.click(screen.getByText("Dig")));
  await act(async () => vi.advanceTimersByTimeAsync(15000));
  expect(screen.getByRole("region", { name: "Library task" })).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Dismiss" }),
  ).not.toBeInTheDocument();
});

it("keeps completed dig progress visible when a background artwork run replaces the current task", async () => {
  const completed = {
    id: 1,
    kind: "digs-start",
    status: "done" as const,
    progress: {
      version: 1 as const,
      sequence: 4,
      state: "done" as const,
      stages: [
        {
          id: "collection",
          name: "Import collection",
          status: "done" as const,
          tracks: 6,
        },
      ],
    },
  };
  function SavedDig() {
    const runs = useRuns();
    return (
      <>
        <button onClick={() => void runs.start("artwork-enrich")}>
          Artwork
        </button>
        <RunProgress digOnly snapshot={completed} />
      </>
    );
  }
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof window.fetch>()
      .mockResolvedValue(
        new Response('{"id":2,"kind":"artwork-enrich","status":"done"}'),
      ),
  );
  render(
    <RunsProvider onComplete={vi.fn()}>
      <SavedDig />
    </RunsProvider>,
  );
  await act(async () => fireEvent.click(screen.getByText("Artwork")));
  expect(screen.getByText("6 tracks owned")).toBeVisible();
});

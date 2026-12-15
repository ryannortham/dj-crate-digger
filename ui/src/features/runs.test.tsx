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
  expect(screen.getByRole("button", { name: "View logs" })).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(JSON.parse(fetch.mock.calls[0][1]!.body as string)).toEqual({
    kind: "sync",
    params: {},
  });
});

it("keeps restore and resume callbacks stable as task state changes", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValue(new Response('{"id":1,"kind":"sync","status":"done"}'));
  vi.stubGlobal("fetch", fetch);
  const complete = vi.fn();
  const restores = new Set<ReturnType<typeof useRuns>["restore"]>();
  const resumes = new Set<ReturnType<typeof useRuns>["resume"]>();
  function Probe() {
    const runs = useRuns();
    restores.add(runs.restore);
    resumes.add(runs.resume);
    return <button onClick={() => void runs.start("sync")}>Dig</button>;
  }
  render(
    <RunsProvider onComplete={complete}>
      <Probe />
    </RunsProvider>,
  );
  fireEvent.click(screen.getByText("Dig"));
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(1));
  expect(restores.size).toBe(1);
  expect(resumes.size).toBe(1);
});

it("tracks provider sign-ins independently without blocking library tasks", async () => {
  vi.useFakeTimers();
  let finishSoundCloud = false;
  const fetch = vi.fn<typeof window.fetch>(async (path, options) => {
    const url =
      typeof path === "string"
        ? path
        : path instanceof URL
          ? path.href
          : path.url;
    if (url === "/api/runs" && options?.method === "POST") {
      const { kind, params } = JSON.parse(options.body as string) as {
        kind: string;
        params: Record<string, unknown>;
      };
      return new Response(
        JSON.stringify({
          id: kind === "sync" ? 3 : params.name === "tidal" ? 1 : 2,
          kind,
          params,
          status: kind === "sync" ? "done" : "running",
        }),
      );
    }
    if (url.endsWith("/check"))
      return new Response('{"status":"done","message":"Account verified."}');
    if (url === "/api/runs/1")
      return new Response(
        '{"id":1,"kind":"integrations-login","status":"done","result":{"logged_in":true}}',
      );
    if (url === "/api/runs/2")
      return new Response(
        JSON.stringify({
          id: 2,
          kind: "integrations-login",
          status: finishSoundCloud ? "done" : "running",
          result: { logged_in: true },
        }),
      );
    throw Error(`Unexpected request: ${url}`);
  });
  vi.stubGlobal("fetch", fetch);
  function Connections() {
    const runs = useRuns();
    return (
      <>
        {["tidal", "soundcloud"].map((name) => (
          <button
            key={name}
            onClick={() =>
              void runs.start(
                "integrations-login",
                { name },
                { label: name, name, kind: "provider" },
              )
            }
          >
            {name}
          </button>
        ))}
        <button onClick={() => void runs.start("sync")}>Dig</button>
        <output>{runs.busy ? "Library busy" : "Library ready"}</output>
        <span>
          {runs.isConnectionBusy("tidal") ? "Tidal busy" : "Tidal ready"}
        </span>
        <span>
          {runs.isConnectionBusy("soundcloud")
            ? "SoundCloud busy"
            : "SoundCloud ready"}
        </span>
      </>
    );
  }
  const complete = vi.fn();
  render(
    <RunsProvider onComplete={complete}>
      <Connections />
    </RunsProvider>,
  );
  await act(async () => fireEvent.click(screen.getByText("tidal")));
  await act(async () => fireEvent.click(screen.getByText("soundcloud")));
  await act(async () => fireEvent.click(screen.getByText("tidal")));
  expect(
    fetch.mock.calls.filter(([path]) => path === "/api/runs"),
  ).toHaveLength(2);
  expect(screen.getByText("Library ready")).toBeVisible();
  expect(screen.getByText("Tidal busy")).toBeVisible();
  expect(screen.getByText("SoundCloud busy")).toBeVisible();
  await act(async () => fireEvent.click(screen.getByText("Dig")));
  expect(complete).toHaveBeenCalledWith(
    expect.objectContaining({ kind: "sync" }),
  );
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Tidal ready")).toBeVisible();
  expect(screen.getByText("SoundCloud busy")).toBeVisible();
  expect(screen.getByText("Library ready")).toBeVisible();
  finishSoundCloud = true;
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("SoundCloud ready")).toBeVisible();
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

it("restores simultaneous sign-ins without taking the library lock", async () => {
  vi.useFakeTimers();
  const runs = ["tidal", "soundcloud"].map((name, index) => ({
    id: index + 1,
    kind: "integrations-login",
    params: { name },
    status: "running",
  }));
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async (path: string) =>
        new Response(
          JSON.stringify(
            path === "/api/runs"
              ? runs
              : runs.find((run) => path === `/api/runs/${run.id}`),
          ),
        ),
    ),
  );
  function Restore() {
    const state = useRuns();
    return (
      <>
        <button onClick={() => void state.restore()}>Restore</button>
        <span>{state.busy ? "Library busy" : "Library ready"}</span>
        <span>
          {state.isConnectionBusy("tidal") ? "Tidal busy" : "Tidal ready"}
        </span>
        <span>
          {state.isConnectionBusy("soundcloud")
            ? "SoundCloud busy"
            : "SoundCloud ready"}
        </span>
      </>
    );
  }
  render(
    <RunsProvider onComplete={vi.fn()}>
      <Restore />
    </RunsProvider>,
  );
  await act(async () => fireEvent.click(screen.getByText("Restore")));
  expect(screen.getByText("Library ready")).toBeVisible();
  expect(screen.getByText("Tidal busy")).toBeVisible();
  expect(screen.getByText("SoundCloud busy")).toBeVisible();
});
it("ignores running downloads, dig preparation, and passive enrichment during restore", async () => {
  const runs = [
    {
      id: 1,
      kind: "downloads-add",
      params: { download_id: 9 },
      status: "running" as const,
    },
    {
      id: 2,
      kind: "digs-prepare",
      params: { source: "test" },
      status: "running" as const,
    },
    {
      id: 3,
      kind: "artwork-enrich",
      params: { track_ids: [42] },
      status: "running" as const,
    },
    {
      id: 4,
      kind: "genres-enrich",
      params: { track_ids: [42], visible: true },
      status: "running" as const,
    },
  ];
  const fetch = vi.fn<typeof window.fetch>(async (path) => {
    if (path === "/api/runs") return Response.json(runs);
    const url =
      typeof path === "string"
        ? path
        : path instanceof URL
          ? path.href
          : path.url;
    throw Error(`Unexpected request: ${url}`);
  });
  vi.stubGlobal("fetch", fetch);
  function Restore() {
    const state = useRuns();
    return (
      <>
        <button onClick={() => void state.restore()}>Restore</button>
        <button onClick={() => void state.resume(runs[0])}>
          Resume download
        </button>
        <span>{state.busy ? "Library busy" : "Library ready"}</span>
      </>
    );
  }
  render(
    <RunsProvider onComplete={vi.fn()}>
      <Restore />
    </RunsProvider>,
  );
  await act(async () => fireEvent.click(screen.getByText("Restore")));
  await act(async () => fireEvent.click(screen.getByText("Resume download")));
  expect(screen.getByText("Library ready")).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("recovers automatically from transient polling failures", async () => {
  vi.useFakeTimers();
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(
      new Response('{"id":7,"kind":"digs-start","status":"running"}'),
    )
    .mockRejectedValueOnce(Error("offline"))
    .mockRejectedValueOnce(Error("still offline"))
    .mockResolvedValueOnce(
      new Response('{"id":7,"kind":"digs-start","status":"done"}'),
    );
  vi.stubGlobal("fetch", fetch);
  const complete = vi.fn();
  mount(complete);
  await act(async () => fireEvent.click(screen.getByText("Dig")));
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Busy")).toBeVisible();
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Busy")).toBeVisible();
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Idle")).toBeVisible();
  expect(complete).toHaveBeenCalledTimes(1);
});

it("repeated polling failures keep the lock and allow checking the same task", async () => {
  vi.useFakeTimers();
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(
      new Response('{"id":7,"kind":"sync","status":"running"}'),
    )
    .mockRejectedValueOnce(Error("offline"))
    .mockRejectedValueOnce(Error("offline"))
    .mockRejectedValueOnce(Error("offline"))
    .mockResolvedValueOnce(
      new Response('{"id":7,"kind":"sync","status":"done"}'),
    );
  vi.stubGlobal("fetch", fetch);
  mount();
  await act(async () => fireEvent.click(screen.getByText("Dig")));
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Busy")).toBeVisible();
  fireEvent.click(screen.getByText("Dig"));
  expect(fetch).toHaveBeenCalledTimes(4);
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

it("keeps concurrent provider progress separate in the dig panel", () => {
  const providers = ["Tidal", "Beatport", "SoundCloud"];
  function panel(sequence: number) {
    const stages = providers.map((label, index) => ({
      id: "enrichment:" + label.toLowerCase(),
      name: "Update track links and artwork - " + label,
      status:
        sequence === 2 && index === 0
          ? ("done" as const)
          : ("running" as const),
      track_links: 2,
      track_images: index === 2 ? 0 : sequence,
      artist_images: index === 0 ? sequence - 1 : 0,
    }));
    return (
      <RunsProvider onComplete={vi.fn()}>
        <RunProgress
          digOnly
          openActivity={vi.fn()}
          snapshot={{
            id: 1,
            kind: "digs-start",
            status: "running",
            progress: { version: 1, sequence, state: "running", stages },
          }}
        />
      </RunsProvider>
    );
  }
  const view = render(panel(1));
  for (const label of providers) {
    expect(
      screen.getByRole("button", {
        name: "Updating track links and artwork - " + label,
      }),
    ).toBeVisible();
  }
  expect(screen.queryByText("Dig is running…")).toBeNull();
  expect(screen.queryByRole("button", { name: "View logs" })).toBeNull();
  view.rerender(panel(2));
  expect(
    screen.getByRole("button", {
      name: "Updated track links and artwork - Tidal",
    }),
  ).toBeVisible();
  expect(
    screen.getByRole("button", {
      name: "Updating track links and artwork - Beatport",
    }),
  ).toBeVisible();
  const tidal = view.container.querySelector('[data-stage="enrichment:tidal"]');
  expect(tidal).toHaveTextContent("2 track links found");
  expect(tidal).toHaveTextContent("2 track images found");
  expect(tidal).toHaveTextContent("1 artist image found");
  expect(screen.getByRole("status")).toHaveTextContent(
    "Updating track links and artwork - SoundCloud",
  );
});

import { TooltipProvider } from "@/components/ui/tooltip";
import { toast } from "@/components/ui/toast";
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
} from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/lib/api";
import { saveLibraryLocation } from "@/lib/library-location";
import type { Track } from "@/lib/types";
import { TrackList, useLibrary } from "./library";
import { useLibraryPages } from "./library-pages";
import { applyArtwork } from "./artwork-loader";
import { adjacentPlayableTrack, isQueuedTrack } from "./playback-tracks";
import { PlaybackProvider, usePlaybackActions } from "./playback";
import { QueueDock, PlayQueue } from "./play-queue";

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  sessionStorage.clear();
});

it("keeps the playing list through navigation, pagination and a filtered review", async () => {
  const tracks = [1, 2, 3, 4, 5, 6, 7].map((track_id) => ({
    track_id,
    title: "Track " + track_id,
    artist: "Artist",
    links: [{ provider: "tidal" }],
  }));
  const key = ["library", "queue"];
  queryClient.setQueryData(key, {
    items: tracks.slice(0, 5),
    total: 6,
    scanned: 5,
    order_key: "fixed",
    exhausted: false,
  });
  queryClient.setQueryData(["library", "reviewed"], {
    items: [tracks[0], tracks[6]],
    scanned: 2,
    exhausted: true,
  });
  queryClient.setQueryData(["library", "reviewed", "contains=7"], {
    items: [tracks[6]],
    scanned: 1,
    exhausted: true,
  });
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) =>
      url.startsWith("/api/queue?limit=25&offset=5")
        ? Promise.resolve(
            Response.json({ items: [tracks[5]], total: 6, order_key: "fixed" }),
          )
        : new Promise<Response>(() => {}),
    ),
  );
  const { result, rerender } = renderHook(
    ({ view }: { view: "queue" | "reviewed" | "people" }) => {
      const library = useLibrary(view);
      return { ...library, actions: usePlaybackActions(library) };
    },
    {
      initialProps: { view: "queue" },
      wrapper: ({ children }) => (
        <QueryClientProvider client={queryClient}>
          {children}
        </QueryClientProvider>
      ),
    },
  );
  act(() => result.current.playTrack(4));
  rerender({ view: "people" });
  act(() => result.current.inspect(tracks[2], [tracks[2]]));
  expect(result.current.actions.previousInQueue?.track_id).toBe(3);
  expect(result.current.actions.nextTrack?.track_id).toBe(5);
  rerender({ view: "reviewed" });
  expect(result.current.selected?.track_id).toBe(1);
  act(() => result.current.select(1));
  act(() => {
    result.current.setFilters([
      { kind: "contains", value: "7", label: "Contains 7" },
    ]);
    result.current.setFiltersOpen(true);
  });
  await vi.waitFor(() => expect(result.current.selected?.track_id).toBe(7));
  expect(result.current.playbackTrack?.track_id).toBe(4);
  act(() => {
    void result.current.continuation?.loadMore();
  });
  await vi.waitFor(() =>
    expect(result.current.actions.followingTrack?.track_id).toBe(6),
  );
  act(() => result.current.actions.advancePlayback());
  expect(result.current.playbackTrack?.track_id).toBe(5);
  expect(result.current.selected?.track_id).toBe(7);
  queryClient.setQueryData(key, {
    items: [tracks[0]],
    total: 1,
    scanned: 1,
    exhausted: true,
  });
  rerender({ view: "queue" });
  expect(result.current.actions.previousInQueue?.track_id).toBe(4);
  expect(result.current.actions.nextTrack?.track_id).toBe(6);
  localStorage.removeItem("track-filters-reviewed");
});

it("keeps the pinned queue scroll offset when navigation replaces its host", () => {
  const track = { track_id: 1, artist: "A", title: "T" };
  const show = (target: HTMLElement) => (
    <TooltipProvider>
      <QueueDock value={{ pinned: true, target, setPinned: vi.fn() }}>
        <PlayQueue current={track} tracks={[track]} />
      </QueueDock>
    </TooltipProvider>
  );
  const a = document.createElement("div"),
    b = document.createElement("div");
  const { rerender } = render(show(a));
  a.querySelector(".play-queue-scroll")!.scrollTop = 539;
  rerender(show(b));
  expect(b.querySelector(".play-queue-scroll")!.scrollTop).toBe(539);
});

it("keeps the play order through reviews, paging and skips without changing library rank", async () => {
  const tracks: Track[] = [1, 2, 3, 4, 5].map((track_id) => ({
    track_id,
    title: "Track " + track_id,
    artist: "Artist",
    links: [{ provider: "tidal", url: "https://tidal.com/track/" + track_id }],
  }));
  const key = ["library", "queue"];
  queryClient.setQueryData(key, {
    items: tracks.slice(0, 4),
    scanned: 4,
    total: 5,
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise(() => {})),
  );
  const { result } = renderHook(
    () => {
      const library = useLibrary("queue");
      return { ...library, ...usePlaybackActions(library) };
    },
    {
      wrapper: ({ children }) => (
        <QueryClientProvider client={queryClient}>
          {children}
        </QueryClientProvider>
      ),
    },
  );
  const order = () =>
    result.current.playbackTracks.map((track) => track.track_id);
  act(() => result.current.playTrack(1));
  const scope = result.current.playbackScope;
  expect(scope).toBeTruthy();
  act(() => result.current.reorderPlayback(4, 2));
  expect(result.current.nextTrack?.track_id).toBe(4);
  expect(result.current.followingTrack?.track_id).toBe(2);
  expect(result.current.playbackScope).toBe(scope);
  expect(result.current.tracks.map((track) => track.track_id)).toEqual([
    1, 2, 3, 4,
  ]);
  act(() => result.current.advancePlayback());
  act(() => result.current.reorderPlayback(1, 3));
  expect(order()).toEqual([1, 4, 2, 3]);
  queryClient.setQueryData(key, {
    items: tracks.map((track) =>
      track.track_id === 2 ? { ...track, verdict: "up" } : track,
    ),
    scanned: 5,
    total: 5,
    exhausted: true,
  });
  await vi.waitFor(() => expect(order()).toEqual([1, 4, 2, 3, 5]));
  expect(result.current.nextTrack?.track_id).toBe(3);
  expect(result.current.followingTrack?.track_id).toBe(5);
  act(() => result.current.playTrack(1));
  expect(order()).toEqual([1, 2, 3, 4, 5]);
});

it("publishes player reviews for dig snapshots and reconciles a failed save", async () => {
  let respond!: (response: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          respond = resolve;
        }),
    ),
  );
  const { result } = renderHook(() => useLibrary("dig"), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });
  const track: Track = {
    track_id: 7,
    title: "Track",
    artist: "Artist",
    verdict: "down",
  };
  const notify = vi.spyOn(toast, "add");
  let saving!: Promise<void>;
  await act(async () => {
    saving = result.current.review(track, "up");
  });
  expect(queryClient.getQueryData(["track-reviews"])).toEqual({
    7: { verdict: "up" },
  });
  await act(async () => {
    respond(new Response("{}", { status: 500 }));
  });
  await act(async () => {
    respond(new Response(JSON.stringify({ review: "down" })));
    await saving;
  });
  expect(queryClient.getQueryData(["track-reviews"])).toEqual({
    7: { verdict: "down" },
  });
  expect(notify).toHaveBeenCalledWith(
    expect.objectContaining({
      type: "error",
      description: "Review not saved.",
    }),
  );
});

it.each(["up", "down", "dismiss"] as const)(
  "keeps the row but skips a %s verdict in the queue even after a lost response",
  async (verdict) => {
    const tracks: Track[] = [1, 2, 3].map((track_id) => ({
      track_id,
      artist: "Producer",
      title: "Discovery " + track_id,
      links: [
        { provider: "tidal", url: "https://tidal.com/track/" + track_id },
      ],
    }));
    queryClient.setQueryData(["library", "queue"], {
      items: tracks,
      scanned: 3,
      exhausted: true,
    });
    const fetch = vi.fn((url: string) => {
      if (url === "/api/tracks/2/review")
        return Promise.resolve(new Response("{}", { status: 500 }));
      if (url === "/api/tracks/2")
        return Promise.resolve(Response.json({ review: verdict }));
      return new Promise<Response>(() => {});
    });
    vi.stubGlobal("fetch", fetch);
    const notify = vi.spyOn(toast, "add");
    const { result } = renderHook(() => useLibrary("queue"), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={queryClient}>
          {children}
        </QueryClientProvider>
      ),
    });
    act(() => result.current.playTrack(1));
    await act(() => result.current.review(tracks[1], verdict));
    expect(
      fetch.mock.calls.filter(([url]) => url.endsWith("/review")),
    ).toHaveLength(1);
    expect(fetch.mock.calls.some(([url]) => url === "/api/tracks/2")).toBe(
      true,
    );
    expect(result.current.tracks.map((t) => t.track_id)).toEqual([1, 2, 3]);
    expect(result.current.tracks[1].verdict).toBe(verdict);
    expect(
      result.current.playbackTracks
        .filter((t) => isQueuedTrack(t))
        .map((t) => t.track_id),
    ).toEqual([1, 3]);
    expect(
      adjacentPlayableTrack(result.current.playbackTracks, 1, 1)?.track_id,
    ).toBe(3);
    expect(notify).not.toHaveBeenCalled();
  },
);

it("keeps a missed lookup in place through pagination and hides it on the next visit", async () => {
  const song = {
    track_id: 501,
    artist: "Producer",
    title: "Missing",
    links: [],
  };
  const linked = {
    ...song,
    track_id: 502,
    title: "Linked",
    links: [{ provider: "tidal" }],
  };
  const fresh = { ...linked, track_id: 503, title: "Fresh" };
  let retry: string | undefined;
  const ids = () => result.current.tracks.map((track) => track.track_id);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.startsWith("/api/queue?")) {
        const items = [
          { ...song, artwork_retry_at: retry },
          { ...linked, artwork_retry_at: retry },
        ];
        return Response.json({
          items: url.includes("limit=12&") ? items : [...items, fresh],
          total: 3,
        });
      }
      if (url === "/api/runs") return Response.json({ status: "done" });
      return Response.json({ items: [], people: [] });
    }),
  );
  const { result, rerender } = renderHook(
    ({ view }: { view: "queue" | "reviewed" }) => useLibrary(view),
    {
      initialProps: { view: "queue" },
      wrapper: ({ children }) => (
        <QueryClientProvider client={queryClient}>
          {children}
        </QueryClientProvider>
      ),
    },
  );
  await vi.waitFor(() => expect(ids()).toEqual([501, 502]));
  retry = new Date(Date.now() + 3_600_000).toISOString();
  act(() => applyArtwork({ items: [song], people: [] }));
  await act(() => result.current.load(true));
  expect(ids()).toEqual([501, 502, 503]);
  await act(() =>
    queryClient.refetchQueries({ queryKey: ["library", "queue"] }),
  );
  expect(ids()).toEqual([501, 502, 503]);
  rerender({ view: "reviewed" });
  rerender({ view: "queue" });
  expect(ids()).toEqual([502, 503]);
  await vi.waitFor(() => expect(ids()).toEqual([502]));
  expect(result.current.selected?.track_id).toBe(502);
  retry = new Date(Date.now() - 1).toISOString();
  await act(() => result.current.load());
  await vi.waitFor(() => expect(ids()).toEqual([501, 502]));
});

function mountQueue() {
  function QueueView() {
    return (
      <main>
        <TrackList
          library={useLibrary("queue")}
          reviewed={false}
          onOpen={vi.fn()}
          onStartDig={vi.fn()}
          onPlay={vi.fn()}
          onPerson={vi.fn()}
        />
      </main>
    );
  }
  render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <PlaybackProvider track={null} autoplay={0}>
          <QueueView />
        </PlaybackProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

it("restores cached rows and scroll before a link recheck replaces the loaded range", async () => {
  const retry = new Date(Date.now() + 3_600_000).toISOString();
  const items = Array.from({ length: 14 }, (_, index) => ({
    track_id: index + 1,
    artist: "Producer",
    title: `Track ${index + 1}`,
    links: index < 12 ? [] : [{ provider: "tidal" }],
    artwork_retry_at: retry,
  }));
  queryClient.setQueryData(["library", "queue"], {
    items: items.slice(12),
    hidden: items.slice(0, 12).map((track) => track.track_id),
    total: 14,
    scanned: 14,
    exhausted: true,
    recheckOnReturn: true,
  });
  saveLibraryLocation("queue", { scrollTop: 250, count: 2 });
  const requests: string[] = [];
  let finish!: (response: Response) => void;
  const refresh = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  vi.stubGlobal("fetch", (url: string) => {
    if (url.startsWith("/api/queue?")) {
      requests.push(url);
      return refresh;
    }
    return Promise.resolve(Response.json({}));
  });
  mountQueue();
  const main = screen.getByRole("main");
  expect(main.scrollTop).toBe(250);
  expect(main).toHaveTextContent("Track 14");
  main.scrollTop = 180;
  fireEvent.scroll(main);
  finish(
    Response.json({
      items: [...items.slice(0, 13), { ...items[13], title: "Refreshed" }],
      total: 14,
    }),
  );
  await screen.findByText("Refreshed");
  expect(main.scrollTop).toBe(180);
  expect(requests).toEqual(["/api/queue?limit=14&offset=0"]);
});

it("caps filtered refreshes and cancels the remaining pages on departure", async () => {
  const search = "contains=artist";
  const items = Array.from({ length: 210 }, (_, i) => ({
    track_id: i + 1,
    artist: "Artist",
    title: `Track ${i + 1}`,
  }));
  queryClient.setQueryData(["library", "queue", search], {
    items,
    total: 300,
    scanned: 210,
    exhausted: false,
    recheckOnReturn: true,
  });
  const requests: string[] = [];
  let signal: AbortSignal | undefined;
  vi.stubGlobal("fetch", (url: string, options: RequestInit) => {
    requests.push(url);
    if (requests.length === 1)
      return Promise.resolve(
        Response.json({ items: items.slice(0, 200), total: 300 }),
      );
    signal = options.signal ?? undefined;
    return new Promise<Response>(() => {});
  });
  const { result, rerender } = renderHook(
    (listening: boolean) => useLibraryPages("queue", search, null, listening),
    {
      initialProps: true,
      wrapper: ({ children }) => (
        <QueryClientProvider client={queryClient}>
          {children}
        </QueryClientProvider>
      ),
    },
  );
  await vi.waitFor(() =>
    expect(requests).toEqual([
      "/api/queue?limit=200&offset=0&contains=artist",
      "/api/queue?limit=10&offset=200&contains=artist",
    ]),
  );
  expect(result.current.query.data?.items).toHaveLength(210);
  rerender(false);
  expect(signal?.aborted).toBe(true);
});

it("scans past fully hidden queue pages and advances by the raw offset", async () => {
  const offsets: number[] = [];
  const retry = new Date(Date.now() + 3_600_000).toISOString();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (!url.startsWith("/api/queue?")) return Response.json({});
      const offset = Number(
        new URL(url, "https://test").searchParams.get("offset"),
      );
      offsets.push(offset);
      const items = [offset, offset + 1].map((index) => ({
        track_id: index + 600,
        title: "Track " + index,
        artist: "Producer",
        artwork_retry_at: retry,
        links: index === 3 ? [{ provider: "tidal" }] : [],
      }));
      return Response.json({ items, total: 6, order_key: "stable" });
    }),
  );
  const { result } = renderHook(() => useLibrary("queue"), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });
  await vi.waitFor(() => expect(result.current.tracks[0]?.track_id).toBe(603));
  expect(result.current.hasMore).toBe(true);
  await act(() => result.current.load(true));
  expect(offsets).toEqual([0, 2, 4]);
  expect(result.current.hasMore).toBe(false);
  expect(result.current.queue?.total).toBe(1);
});

it("requests 15 reviewed tracks initially and 25 on continuation", async () => {
  const firstPage = Array.from({ length: 15 }, (_, index) => ({
    track_id: index + 1,
    artist: "Producer",
    title: `Reviewed ${index + 1}`,
    verdict: "up" as const,
  }));
  const fetch = vi.fn((url: string) => {
    if (url.startsWith("/api/tracks/reviewed?limit=15&offset=0"))
      return Promise.resolve(Response.json({ items: firstPage, total: 40 }));
    if (url.startsWith("/api/tracks/reviewed?limit=25&offset=15"))
      return Promise.resolve(
        Response.json({
          items: [
            {
              track_id: 16,
              artist: "Producer",
              title: "Reviewed 16",
              verdict: "up",
            },
          ],
          total: 40,
        }),
      );
    return Promise.resolve(Response.json({ items: [], total: 0 }));
  });
  vi.stubGlobal("fetch", fetch);
  const { result } = renderHook(() => useLibrary("reviewed"), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });
  await vi.waitFor(() => expect(result.current.tracks).toHaveLength(15));
  await act(() => result.current.load(true));
  expect(
    fetch.mock.calls.some(([url]) =>
      String(url).startsWith("/api/tracks/reviewed?limit=15&offset=0"),
    ),
  ).toBe(true);
  expect(
    fetch.mock.calls.some(([url]) =>
      String(url).startsWith("/api/tracks/reviewed?limit=25&offset=15"),
    ),
  ).toBe(true);
  expect(result.current.tracks).toHaveLength(16);
});

it("retries a failed queue without leaking provider or database details", async () => {
  const notify = vi.spyOn(toast, "add");
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(
      Response.json(
        { detail: "RuntimeError: /var/tmp/local.sqlite [SQL: SELECT 1]" },
        { status: 502 },
      ),
    )
    .mockResolvedValueOnce(Response.json({ items: [], total: 0 }));
  vi.stubGlobal("fetch", fetch);

  mountQueue();

  const retry = await screen.findByRole("button", { name: "Retry" });
  expect(retry).toBeVisible();
  expect(screen.queryByText("No new tracks")).toBeNull();
  expect(document.body).not.toHaveTextContent("local.sqlite");
  expect(document.body).not.toHaveTextContent("SELECT 1");
  expect(notify).not.toHaveBeenCalled();

  fireEvent.click(retry);
  expect(await screen.findByText("No new tracks")).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
});

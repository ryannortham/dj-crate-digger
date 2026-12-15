import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";
import {
  useArtworkPending,
  coverKey,
  portraitKey,
} from "@/lib/artwork-pending";
import { api, ApiError, queryClient } from "@/lib/api";
import type { InfiniteData } from "@tanstack/react-query";
import type {
  HistoryPerson,
  Page,
  PersonProfile,
  Queue,
  Track,
} from "@/lib/types";
import { applyArtwork, enrichArtwork, requestArtwork } from "./artwork-loader";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: vi.fn(),
}));

beforeEach(() => {
  vi.useFakeTimers();
  vi.mocked(api).mockReset();
});
afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.useRealTimers();
});
const cover = "https://resources.tidal.com/images/cover/320x320.jpg";
const photo = "https://resources.tidal.com/images/person/320x320.jpg";
const track = (id: number): Track => ({
  track_id: id,
  title: `Song ${id}`,
  artist: "Artist",
  verdict: "up",
  facts: {
    dj_people: [{ person_id: 7, name: "DJ" }],
    credits: [{ person_id: 7, name: "DJ", role: "artist" }],
  },
  appearances: [
    { title: "Set", curator_people: [{ person_id: 7, name: "DJ" }] },
  ],
});
const snapshot = (id: number) => ({
  items: [{ track_id: id, links: [{ provider: "tidal", artwork_url: cover }] }],
  people: [
    { person_id: 7, name: "DJ", artwork: [{ provider: "tidal", url: photo }] },
  ],
});

it("patches images and shared portraits while retaining reviews, ordering and page metadata", () => {
  const items = [track(2), track(1)];
  const page = {
    items,
    total: 80,
    scanned: 50,
    exhausted: false,
    presentation_id: "receipt",
  };
  queryClient.setQueryData(["library", "queue", ""], page);
  queryClient.setQueryData(["track", 1], {
    ...items[1],
    review: "down",
    related_tracks: [items[0]],
  });
  const history: InfiniteData<Page<HistoryPerson>> = {
    pages: [
      {
        items: [
          {
            name: "DJ",
            checked_at: "2026-10-26",
            sets: [],
            recommendations: items,
          },
        ],
        total: 2,
      },
      {
        items: [{ name: "Older DJ", recommendations: null }],
        total: 2,
        offset: 1,
      },
    ],
    pageParams: [0, 1],
  };
  queryClient.setQueryData(["search-history", "test", ""], history);
  applyArtwork(snapshot(1));
  const result = queryClient.getQueryData<Queue>(["library", "queue", ""])!;
  expect(result).toMatchObject({
    total: 80,
    scanned: 50,
    exhausted: false,
    presentation_id: "receipt",
  });
  expect(result.items.map((item) => item.track_id)).toEqual([2, 1]);
  expect(result.items[1]).toMatchObject({
    verdict: "up",
    links: [{ artwork_url: cover }],
  });
  expect(result.items[0].facts?.dj_people?.[0].artwork?.[0].url).toBe(photo);
  expect(queryClient.getQueryData<Track>(["track", 1])).toMatchObject({
    review: "down",
    appearances: [{ curator_people: [{ artwork: [{ url: photo }] }] }],
  });
  const saved = queryClient.getQueryData<InfiniteData<Page<HistoryPerson>>>([
    "search-history",
    "test",
    "",
  ])!;
  expect(saved.pageParams).toEqual([0, 1]);
  expect(saved.pages[1]).toEqual(history.pages[1]);
  expect(saved.pages[0]).toMatchObject({
    total: 2,
    items: [{ checked_at: "2026-10-26", sets: [] }],
  });
  expect(
    saved.pages[0].items[0].recommendations?.map((item) => item.track_id),
  ).toEqual([2, 1]);
  expect(saved.pages[0].items[0].recommendations?.[1]).toMatchObject({
    verdict: "up",
    links: [{ artwork_url: cover }],
  });
  applyArtwork(snapshot(2));
  expect(
    queryClient.getQueryData<Track>(["track", 1])?.related_tracks,
  ).toMatchObject([
    { track_id: 2, verdict: "up", links: [{ artwork_url: cover }] },
  ]);
});

it("updates artist collection and recommendation pages without losing metadata or pagination", () => {
  const profile: PersonProfile = {
    person_id: 7,
    name: "DJ",
    role: "dj",
    collection: {
      items: [{ ...track(1), play_count: 4, genre: "House" }],
      total: 25,
      offset: 0,
    },
    recommendations: { items: [track(2)], total: 1 },
    tracklists: { items: [], total: 0 },
  };
  const next = {
    ...profile,
    collection: { items: [track(3)], total: 25, offset: 20 },
  };
  queryClient.setQueryData(["people", 7, "dj"], profile);
  queryClient.setQueryData(["people", 7, "dj", "collection"], {
    pages: [profile, next],
    pageParams: [0, 20],
  });
  applyArtwork(snapshot(1));
  expect(queryClient.getQueryData(["people", 7, "dj"])).toMatchObject({
    artwork: [{ url: photo }],
    collection: {
      total: 25,
      offset: 0,
      items: [
        { play_count: 4, genre: "House", links: [{ artwork_url: cover }] },
      ],
    },
  });
  const pages = queryClient.getQueryData<InfiniteData<PersonProfile>>([
    "people",
    7,
    "dj",
    "collection",
  ])!;
  expect(pages.pageParams).toEqual([0, 20]);
  expect(pages.pages[0].collection.items[0].links?.[0].artwork_url).toBe(cover);
  expect(pages.pages[1].collection).toMatchObject(next.collection);
  applyArtwork(snapshot(2));
  expect(
    queryClient.getQueryData<PersonProfile>(["people", 7, "dj"])!
      .recommendations?.items[0],
  ).toMatchObject({ verdict: "up", links: [{ artwork_url: cover }] });
});

it("waits quietly for another run and displays partial arrivals before completion", async () => {
  queryClient.setQueryData(["library", "queue", ""], {
    items: [track(3)],
    total: 1,
  });
  vi.mocked(api)
    .mockRejectedValueOnce(new ApiError("busy", 409))
    .mockResolvedValueOnce({ id: 8, status: "running" })
    .mockResolvedValueOnce(snapshot(3))
    .mockResolvedValueOnce({ id: 8, status: "done" })
    .mockResolvedValueOnce(snapshot(3));
  let done = false;
  const task = enrichArtwork([3]).then(() => {
    done = true;
  });
  await vi.advanceTimersByTimeAsync(1200);
  expect(done).toBe(false);
  expect(
    queryClient.getQueryData<Queue>(["library", "queue", ""])!.items[0]
      .links?.[0].artwork_url,
  ).toBe(cover);
  await vi.advanceTimersByTimeAsync(1200);
  await task;
  expect(done).toBe(true);
  const count = vi.mocked(api).mock.calls.length;
  await vi.advanceTimersByTimeAsync(5000);
  expect(api).toHaveBeenCalledTimes(count);
});

it("deduplicates overlapping pages and processes newly appended tracks", async () => {
  const submitted: number[][] = [];
  vi.mocked(api).mockImplementation(async (path, options) => {
    if (path === "/api/runs") {
      const body = JSON.parse(options!.body as string) as {
        params: { track_ids: number[] };
      };
      submitted.push(body.params.track_ids);
      return { id: 1, status: "done" };
    }
    return { items: [], people: [] };
  });
  const first = requestArtwork([track(101), track(102)]);
  const second = requestArtwork([track(101), track(102), track(103)]);
  await Promise.all([first, second]);
  expect(submitted).toEqual([[101, 102], [103]]);
  await requestArtwork([track(101), track(102), track(103)]);
  expect(submitted).toHaveLength(2);
});

it("skips recent lookups individually and retries at the deadline", async () => {
  const retry = new Date(Date.now() + 3_600_000).toISOString();
  const recent = { ...track(111), artwork_retry_at: retry, facts: {} };
  vi.mocked(api).mockImplementation(async (path) =>
    path === "/api/runs"
      ? { id: 1, status: "done" }
      : { items: [], people: [] },
  );
  await vi.advanceTimersByTimeAsync(3_599_999);
  await requestArtwork([recent, track(112)]);
  await vi.advanceTimersByTimeAsync(1);
  await requestArtwork([recent, track(112)]);
  expect(vi.mocked(api).mock.calls.map(([path]) => path)).toEqual([
    "/api/runs",
    "/api/artwork?track_ids=112",
    "/api/runs",
    "/api/artwork?track_ids=111",
  ]);
});

it("continues budget-deferred work but stops when no progress is possible", async () => {
  const reports = [
    { used: 2, completed: 1, deferred: 1 },
    { used: 2, completed: 0, deferred: 1 },
  ];
  vi.mocked(api).mockImplementation(async (path) =>
    path === "/api/runs"
      ? { id: 1, status: "done", result: { enrichment: reports.shift() } }
      : { items: [], people: [] },
  );
  await requestArtwork([track(201)]);
  expect(reports).toHaveLength(0);
  expect(
    vi.mocked(api).mock.calls.filter(([path]) => path === "/api/runs"),
  ).toHaveLength(2);
});

it("leaves the list intact on an artwork failure and skips complete images", async () => {
  const state = renderHook(() => useArtworkPending(coverKey(301)));
  const item = track(301);
  queryClient.setQueryData(["library", "queue", ""], {
    items: [item],
    total: 1,
  });
  vi.mocked(api).mockRejectedValue(new ApiError("offline", 500));
  let task: Promise<void>;
  act(() => {
    task = requestArtwork([item]);
  });
  expect(state.result.current).toBe(true);
  await act(async () => {
    await task;
  });
  expect(state.result.current).toBe(false);
  expect(
    queryClient.getQueryData<Queue>(["library", "queue", ""])!.items,
  ).toEqual([item]);
  await requestArtwork([
    {
      track_id: 302,
      title: "Ready",
      artist: "Artist",
      links: [{ provider: "tidal", artwork_url: cover }],
    },
  ]);
  expect(api).toHaveBeenCalledTimes(1);
});

it("settles individual misses and failures while other images are still pending", async () => {
  const state = renderHook(() => ({
    first: useArtworkPending(coverKey(401)),
    second: useArtworkPending(coverKey(402)),
    portrait: useArtworkPending(portraitKey(7)),
  }));
  vi.mocked(api)
    .mockResolvedValueOnce({ id: 9, status: "running" })
    .mockResolvedValueOnce({
      items: [],
      people: [],
      pending: { tracks: [402], people: [7] },
    })
    .mockResolvedValueOnce({ id: 9, status: "running" })
    .mockResolvedValueOnce({
      items: [],
      people: [],
      pending: { tracks: [402], people: [] },
    })
    .mockResolvedValueOnce({ id: 9, status: "failed" })
    .mockResolvedValueOnce({
      items: [],
      people: [],
      pending: { tracks: [402], people: [] },
    });
  let task: Promise<void>;
  act(() => {
    task = requestArtwork([track(401), track(402)]);
  });
  expect(state.result.current).toEqual({
    first: true,
    second: true,
    portrait: true,
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
  expect(state.result.current).toEqual({
    first: false,
    second: true,
    portrait: true,
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1200);
  });
  expect(state.result.current).toEqual({
    first: false,
    second: true,
    portrait: false,
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1200);
    await task;
  });
  expect(state.result.current).toEqual({
    first: false,
    second: false,
    portrait: false,
  });
});

it("shares batching and spinners with standalone people without colliding with track IDs", async () => {
  const state = renderHook(() => useArtworkPending(portraitKey(501)));
  const submitted: unknown[] = [];
  vi.mocked(api).mockImplementation(async (path, options) => {
    if (path === "/api/runs") {
      const body = JSON.parse(options!.body as string) as { params: unknown };
      submitted.push(body.params);
      return { id: 1, status: "done" };
    }
    return {
      items: [],
      people: [
        {
          person_id: 501,
          name: "OOTORO",
          artwork: [
            {
              provider: "tidal",
              url: photo,
              profile_url: "https://tidal.com/browse/artist/18308401",
            },
          ],
        },
      ],
      pending: { tracks: [], people: [] },
    };
  });
  let task: Promise<void>;
  act(() => {
    task = requestArtwork([], [{ person_id: 501, name: "OOTORO" }]);
  });
  expect(state.result.current).toBe(true);
  await act(async () => {
    await Promise.all([
      task,
      requestArtwork([track(501)], [{ person_id: 501, name: "OOTORO" }]),
    ]);
  });
  expect(submitted).toEqual([
    { track_ids: [], person_ids: [501] },
    { track_ids: [501] },
  ]);
  expect(state.result.current).toBe(false);
  expect(queryClient.getQueryData(["artwork-people"])).toMatchObject({
    501: {
      name: "OOTORO",
      artwork: [
        { url: photo, profile_url: "https://tidal.com/browse/artist/18308401" },
      ],
    },
  });
  await requestArtwork([], [{ person_id: 501, name: "OOTORO" }]);
  expect(submitted).toHaveLength(2);
});

it("batches new portraits once and settles only the missing artist before the pending result", async () => {
  const people = [
    { person_id: 601, name: "OOTORO" },
    { person_id: 602, name: "Missing" },
  ];
  const pending = renderHook(() => ({
    first: useArtworkPending(portraitKey(601)),
    second: useArtworkPending(portraitKey(602)),
  }));
  vi.mocked(api)
    .mockResolvedValueOnce({ id: 10, status: "running" })
    .mockResolvedValueOnce({
      items: [],
      people: [],
      pending: { tracks: [], people: [601] },
    })
    .mockResolvedValueOnce({ id: 10, status: "done" })
    .mockResolvedValueOnce({
      items: [],
      people: [{ ...people[0], artwork: [{ provider: "tidal", url: photo }] }],
      pending: { tracks: [], people: [] },
    });
  let task: Promise<void>;
  act(() => {
    task = requestArtwork([], people);
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
  expect(pending.result.current).toEqual({ first: true, second: false });
  const [path, options] = vi.mocked(api).mock.calls[0];
  expect(path).toBe("/api/runs");
  expect(JSON.parse(options!.body as string)).toEqual({
    kind: "artwork-enrich",
    params: { track_ids: [], person_ids: [601, 602] },
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1200);
    await task;
  });
  expect(pending.result.current).toEqual({ first: false, second: false });
  expect(queryClient.getQueryData(["artwork-people"])).toMatchObject({
    601: { artwork: [{ url: photo }] },
  });
  await requestArtwork([], people);
  expect(api).toHaveBeenCalledTimes(4);
});

it("streams individual track results as SSE progress arrives without waiting for poll timers", async () => {
  const encoder = new TextEncoder();
  const chunks: Uint8Array[] = [];
  let waitNext: (() => void) | undefined;
  let closed = false;
  const push = (event: string, run: Record<string, unknown>) => {
    chunks.push(
      encoder.encode(
        `event: ${event}\ndata: ${JSON.stringify({ run, reset: false })}\n\n`,
      ),
    );
    waitNext?.();
    waitNext = undefined;
  };
  const close = () => {
    closed = true;
    waitNext?.();
    waitNext = undefined;
  };
  const reader = {
    async read() {
      while (!chunks.length && !closed) {
        await new Promise<void>((resolve) => {
          waitNext = resolve;
        });
      }
      const value = chunks.shift();
      return value
        ? { value, done: false as const }
        : { value: undefined, done: true as const };
    },
    cancel: vi.fn().mockResolvedValue(undefined),
    releaseLock: vi.fn(),
  };
  const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
    ok: true,
    status: 200,
    headers: new Headers({ "Content-Type": "text/event-stream" }),
    body: { getReader: () => reader },
  } as unknown as Response);

  const items = [track(701), track(702)];
  queryClient.setQueryData(["library", "queue", ""], { items, total: 2 });
  const state = renderHook(() => ({
    first: useArtworkPending(coverKey(701)),
    second: useArtworkPending(coverKey(702)),
  }));
  vi.mocked(api)
    .mockResolvedValueOnce({
      id: 77,
      status: "running",
      progress: { sequence: 1 },
    })
    .mockResolvedValueOnce({
      items: [],
      people: [],
      pending: { tracks: [701, 702], people: [] },
    })
    .mockResolvedValueOnce({
      items: [
        { track_id: 701, links: [{ provider: "tidal", artwork_url: cover }] },
      ],
      people: [],
      pending: { tracks: [702], people: [] },
    })
    .mockResolvedValueOnce({
      items: [
        { track_id: 701, links: [{ provider: "tidal", artwork_url: cover }] },
      ],
      people: [],
      pending: { tracks: [], people: [] },
    });

  let task: Promise<void>;
  act(() => {
    task = requestArtwork(items);
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
  expect(state.result.current).toEqual({ first: true, second: true });

  // First track resolves via SSE progress without advancing the 1200ms poll timer.
  await act(async () => {
    push("progress", {
      id: 77,
      status: "running",
      progress: { sequence: 2 },
      events: [{ sequence: 2, event: "link_matched" }],
    });
    await vi.advanceTimersByTimeAsync(150);
  });
  expect(state.result.current).toEqual({ first: false, second: true });
  expect(
    queryClient.getQueryData<Queue>(["library", "queue", ""])!.items[0]
      .links?.[0].artwork_url,
  ).toBe(cover);

  // Second track misses and run finishes via SSE complete.
  await act(async () => {
    push("complete", {
      id: 77,
      status: "done",
      progress: { sequence: 3 },
      events: [{ sequence: 3, event: "run_finished" }],
    });
    close();
    await task;
  });
  expect(state.result.current).toEqual({ first: false, second: false });
  expect(fetchSpy).toHaveBeenCalledTimes(1);
  fetchSpy.mockRestore();
});

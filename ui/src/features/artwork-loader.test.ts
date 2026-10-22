import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";
import {
  useArtworkPending,
  coverKey,
  portraitKey,
} from "@/lib/artwork-pending";
import { api, ApiError, queryClient } from "@/lib/api";
import type { Queue, Track } from "@/lib/types";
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
  queryClient.setQueryData(["track", 1], { ...items[1], review: "down" });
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
      submitted.push(JSON.parse(options!.body as string).params.track_ids);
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
      submitted.push(JSON.parse(options!.body as string).params);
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

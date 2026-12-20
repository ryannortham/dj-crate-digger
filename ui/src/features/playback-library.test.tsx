import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/lib/api";
import { useLibrary } from "./library";
import { savePlaybackSession } from "./playback-session";
import { adjacentPlayableTrack } from "./playback-tracks";
import { usePlaybackActions } from "./playback";

afterEach(() => {
  cleanup();
  queryClient.clear();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

const tracks = [1, 2, 3].map((track_id) => ({
  track_id,
  artist: "Producer",
  title: "Track " + track_id,
  links: [{ provider: "tidal" }],
}));

function reviewedPage() {
  return Array.from({ length: 15 }, (_, i) => ({
    ...tracks[0],
    track_id: i + 1,
    verdict: "up" as const,
  }));
}

function library(view: "queue" | "downloads" | "reviewed") {
  return renderHook(
    () => {
      const state = useLibrary(view);
      return { ...state, actions: usePlaybackActions(state) };
    },
    {
      wrapper: ({ children }) => (
        <QueryClientProvider client={queryClient}>
          {children}
        </QueryClientProvider>
      ),
    },
  );
}

it("refills below ten playable tracks, preserving a jump and manual order across pages", async () => {
  const listing = Array.from({ length: 12 }, (_, i) => ({
    ...tracks[0],
    track_id: i + 1,
    links: i === 4 ? [] : tracks[0].links,
  }));
  queryClient.setQueryData(["library", "queue"], {
    items: listing,
    total: 14,
    scanned: 12,
    exhausted: false,
    order_key: "fixed",
  });
  const fetch = vi.fn((url: string) =>
    url.startsWith("/api/queue?")
      ? Promise.resolve(
          Response.json({
            items: [
              { ...tracks[0], track_id: 13, verdict: "down" },
              { ...tracks[0], track_id: 14 },
            ],
            total: 14,
            order_key: "fixed",
          }),
        )
      : new Promise<Response>(() => {}),
  );
  vi.stubGlobal("fetch", fetch);
  const { result } = library("queue");
  act(() => result.current.actions.playTrack(1));
  expect(result.current.continuation?.refill).toBeUndefined();
  act(() => result.current.actions.advancePlayback());
  expect(result.current.continuation?.refill).toBeDefined();
  act(() => result.current.reorderPlayback(12, 8));
  act(() => result.current.actions.playFromQueue(listing[11]));
  expect(result.current.actions.nextTrack?.track_id).toBe(8);
  act(() => {
    void result.current.continuation?.refill?.();
  });
  await waitFor(() =>
    expect(result.current.playbackTracks.at(-1)?.track_id).toBe(14),
  );
  expect(fetch).toHaveBeenCalledWith(
    "/api/queue?limit=25&offset=12",
    expect.anything(),
  );
  expect(result.current.continuation?.more).toBe(false);
  act(() => result.current.actions.selectPlaybackTrack(listing[1]));
  expect(result.current.actions.nextTrack?.track_id).toBe(12);
  expect(result.current.tracks).toHaveLength(14);
});

it("pages ahead through Reviewed and New without advancing or losing a manual order", async () => {
  const reviewed = reviewedPage();
  queryClient.setQueryData(["library", "reviewed"], {
    items: reviewed,
    total: 16,
    scanned: 15,
    exhausted: false,
  });
  const requests: string[] = [];
  vi.stubGlobal("fetch", (url: string) => {
    if (url.startsWith("/api/tracks/reviewed?")) {
      requests.push(url);
      return Promise.resolve(
        requests.length === 1
          ? Response.json({}, { status: 503 })
          : Response.json({
              items: [{ ...reviewed[0], track_id: 16 }],
              total: 16,
            }),
      );
    }
    if (url.startsWith("/api/queue?")) {
      requests.push(url);
      return Promise.resolve(
        Response.json({
          items: [tracks[1], { ...tracks[0], track_id: 17 }],
          total: 2,
        }),
      );
    }
    return new Promise<Response>(() => {});
  });
  const { result } = library("reviewed");
  expect(result.current.actions.nextTrack?.track_id).toBe(2);
  expect(result.current.continuation?.refill).toBeUndefined();
  act(() => result.current.reorderPlayback(15, 2));
  const scroll = () =>
    act(() => {
      expect(result.current.continuation?.refill).toBeUndefined();
      void result.current.continuation?.loadMore();
    });
  scroll();
  await waitFor(() => expect(result.current.continuation?.failed).toBe(true));
  expect(result.current.playbackTracks).toHaveLength(15);
  scroll();
  await waitFor(() => expect(result.current.playbackTracks).toHaveLength(16));
  scroll();
  await waitFor(() => expect(result.current.playbackTracks).toHaveLength(17));
  expect(requests).toEqual([
    "/api/tracks/reviewed?limit=25&offset=15",
    "/api/tracks/reviewed?limit=25&offset=15",
    "/api/queue?limit=12&offset=0",
  ]);
  expect(result.current.playbackTrack?.track_id).toBe(1);
  expect(result.current.actions.nextTrack?.track_id).toBe(15);
  expect(
    result.current.playbackTracks.slice(-2).map((t) => t.track_id),
  ).toEqual([16, 17]);
  expect(result.current.continuation?.more).toBe(false);
});

it.each(["reviewed", "downloads", "artist"] as const)(
  "fills a short %s queue from the top of New once",
  async (source) => {
    const original = tracks.map((track) => ({
      ...track,
      verdict: source === "artist" ? null : ("up" as const),
    }));
    queryClient.setQueryData(["library", "reviewed"], {
      items: original,
      scanned: 3,
      exhausted: true,
    });
    const fetch = vi.fn((url: string) =>
      url.startsWith("/api/queue?")
        ? Promise.resolve(
            Response.json({
              items: [
                tracks[1],
                { ...tracks[0], track_id: 8 },
                { ...tracks[0], track_id: 6, review: "up" },
                { ...tracks[0], track_id: 5 },
              ],
              total: 4,
            }),
          )
        : new Promise<Response>(() => {}),
    );
    vi.stubGlobal("fetch", fetch);
    const { result } = library(
      source === "reviewed" ? "reviewed" : "downloads",
    );
    act(() => {
      if (source === "artist")
        result.current.actions.playRelated(original[0], original);
      else if (source === "reviewed") result.current.actions.playTrack(1);
      else result.current.actions.playHistory(original[0], original);
    });
    act(() => {
      void result.current.continuation?.refill?.();
    });
    const order = () =>
      result.current.playbackTracks.map((track) => track.track_id);
    await waitFor(() => expect(order()).toEqual([1, 2, 3, 8, 5]));
    if (source === "artist") {
      queryClient.setQueryData(["library", "queue"], {
        items: [5, 8, 9].map((track_id) => ({ ...tracks[0], track_id })),
        total: 3,
        scanned: 3,
        exhausted: true,
      });
      await waitFor(() => expect(order()).toEqual([1, 2, 3, 8, 5, 9]));
    }
    act(() => result.current.actions.playFromQueue(original[2]));
    expect(order()).toEqual(
      source === "artist" ? [1, 3, 8, 5, 9] : [1, 3, 8, 5],
    );
    act(() => result.current.actions.advancePlayback());
    expect(result.current.playbackTrack?.track_id).toBe(8);
    expect(result.current.actions.nextTrack?.track_id).toBe(5);
    expect(result.current.continuation?.more).toBe(false);
    expect(
      fetch.mock.calls.filter(([url]) => url.startsWith("/api/queue?")),
    ).toHaveLength(1);
  },
);

it("waits for Reviewed before refilling a restored queue from New", async () => {
  const reviewed = reviewedPage();
  savePlaybackSession({ trackId: 2, time: 12, playing: true });
  queryClient.setQueryData(["track", 2], reviewed[1]);
  let respond!: (response: Response) => void;
  const page = new Promise<Response>((resolve) => {
    respond = resolve;
  });
  const fetch = vi.fn((url: string) =>
    url.startsWith("/api/tracks/reviewed?")
      ? page
      : new Promise<Response>(() => {}),
  );
  vi.stubGlobal("fetch", fetch);
  const { result } = library("reviewed");
  expect(result.current.playbackTrack?.track_id).toBe(2);
  expect(result.current.continuation?.refill).toBeUndefined();

  respond(Response.json({ items: reviewed, total: 65 }));
  await waitFor(() => expect(result.current.playbackTracks).toHaveLength(15));
  expect(result.current.actions.nextTrack?.track_id).toBe(3);
  expect(result.current.continuation?.refill).toBeUndefined();
  expect(fetch.mock.calls.some(([url]) => url.startsWith("/api/queue?"))).toBe(
    false,
  );
});

it("selects the first playable recommendation when the saved recording is gone", async () => {
  savePlaybackSession({ trackId: 99, time: 12, playing: true });
  queryClient.setQueryData(["library", "queue"], {
    items: tracks,
    scanned: 3,
    exhausted: true,
  });
  const fetch = vi.fn((url: string) =>
    url === "/api/tracks/99"
      ? Promise.resolve(Response.json({ detail: "Gone" }, { status: 404 }))
      : new Promise<Response>(() => {}),
  );
  vi.stubGlobal("fetch", fetch);
  const { result } = library("queue");
  await waitFor(() => expect(result.current.playbackTrack?.track_id).toBe(1));
  expect(result.current.selected?.track_id).toBe(1);
  expect(
    fetch.mock.calls.filter(([url]) => url === "/api/tracks/99"),
  ).toHaveLength(1);
});

it("keeps reviewed downloads in displayed order while advancing", () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise<Response>(() => {})),
  );
  const { result } = library("downloads");
  const list = [tracks[2], tracks[0], tracks[1]].map((t) => ({
    ...t,
    verdict: "up" as const,
  }));
  act(() => result.current.playHistory(list[0], list));
  expect(result.current.playbackTracks.map((t) => t.track_id)).toEqual([
    3, 1, 2,
  ]);
  expect(
    adjacentPlayableTrack(
      result.current.playbackTracks,
      3,
      1,
      result.current.playbackIncludesReviewed,
    )?.track_id,
  ).toBe(1);
  act(() => result.current.playRelated(list[1], result.current.playbackTracks));
  expect(result.current.playbackTrack?.track_id).toBe(1);
  expect(
    adjacentPlayableTrack(
      result.current.playbackTracks,
      1,
      1,
      result.current.playbackIncludesReviewed,
    )?.track_id,
  ).toBe(2);
});

it("keeps an inspection through transport changes and resumes following on list play", () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise<Response>(() => {})),
  );
  queryClient.setQueryData(["library", "queue"], {
    items: tracks,
    scanned: 3,
    exhausted: true,
  });
  const { result } = library("queue");
  act(() => result.current.actions.playTrack(1));
  act(() => result.current.inspect(tracks[1]));
  expect(result.current.playbackTrack?.track_id).toBe(1);
  act(() => result.current.actions.playInspected(tracks[1]));
  expect(result.current.actions.nextTrack?.track_id).toBe(3);
  act(() => result.current.actions.advancePlayback());
  expect(result.current.playbackTrack?.track_id).toBe(3);
  expect(result.current.selected?.track_id).toBe(2);
  act(() => result.current.actions.selectPlaybackTrack(tracks[0]));
  expect(result.current.selected?.track_id).toBe(2);
  act(() => result.current.actions.playTrack(2));
  act(() => result.current.actions.advancePlayback());
  expect(result.current.selected?.track_id).toBe(3);
  expect(result.current.actions.autoplay).toBe(6);
});

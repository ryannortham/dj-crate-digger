import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/lib/api";
import { useLibrary } from "./library";
import { savePlaybackSession } from "./playback-session";
import { adjacentPlayableTrack, usePlaybackActions } from "./playback";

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

function library(view: "queue" | "downloads") {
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
  act(() => result.current.actions.navigatePlayback(1));
  expect(result.current.playbackTrack?.track_id).toBe(3);
  expect(result.current.selected?.track_id).toBe(2);
  act(() => result.current.actions.selectPlaybackTrack(tracks[0]));
  expect(result.current.selected?.track_id).toBe(2);
  act(() => result.current.actions.playTrack(2));
  act(() => result.current.actions.navigatePlayback(1));
  expect(result.current.selected?.track_id).toBe(3);
  expect(result.current.actions.autoplay).toBe(6);
});

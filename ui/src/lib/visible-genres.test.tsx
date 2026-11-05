import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, render } from "@testing-library/react";
import { api, ApiError, queryClient } from "@/lib/api";
import {
  applyGenres,
  useGenrePending,
  useVisibleGenre,
} from "./visible-genres";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  api: vi.fn(),
}));

const observers: { node?: Element; notify: IntersectionObserverCallback }[] =
  [];
beforeEach(() => {
  vi.useFakeTimers();
  observers.length = 0;
  vi.mocked(api).mockReset();
  queryClient.setQueryData(["genres"], {
    buckets: [{ id: 1, name: "House", state: "active" }],
  });
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      state: (typeof observers)[number];
      constructor(notify: IntersectionObserverCallback) {
        this.state = { notify };
        observers.push(this.state);
      }
      observe(node: Element) {
        this.state.node = node;
      }
      disconnect() {}
    },
  );
});
afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function Song({
  id,
  tagged = false,
  nodeKey = "first",
}: {
  id: number;
  tagged?: boolean;
  nodeKey?: string;
}) {
  const pending = useGenrePending(id);
  const ref = useVisibleGenre<HTMLDivElement>({
    track_id: id,
    primary_genre: tagged
      ? { id: 1, label: "House", basis: "collection" }
      : null,
  });
  return (
    <div key={nodeKey} ref={ref} aria-busy={pending}>
      Song {id}
    </div>
  );
}

it("keeps genre loading visible until the background run finishes", async () => {
  vi.mocked(api)
    .mockResolvedValueOnce({ id: 7, status: "running" })
    .mockResolvedValueOnce({ id: 7, status: "done", result: { items: [] } });
  const view = render(<Song id={501} />);
  observe(0);
  await vi.advanceTimersByTimeAsync(150);
  expect(view.getByText("Song 501")).toHaveAttribute("aria-busy", "true");
  await vi.advanceTimersByTimeAsync(1000);
  expect(view.getByText("Song 501")).toHaveAttribute("aria-busy", "false");
});
function observe(index: number, visible = true) {
  const observer = observers[index];
  observer.notify(
    [
      {
        target: observer.node!,
        isIntersecting: visible,
        intersectionRatio: visible ? 1 : 0,
      } as IntersectionObserverEntry,
    ],
    {} as IntersectionObserver,
  );
}

it("batches visible untagged instances and leaves offscreen/tagged tracks alone", async () => {
  vi.mocked(api).mockResolvedValue({ status: "done", result: { items: [] } });
  render(
    <>
      <Song id={101} />
      <Song id={101} />
      <Song id={102} />
      <Song id={103} tagged />
    </>,
  );
  observe(0);
  observe(1);
  await vi.advanceTimersByTimeAsync(150);
  expect(api).toHaveBeenCalledTimes(1);
  expect(JSON.parse(vi.mocked(api).mock.calls[0][1]!.body as string)).toEqual({
    kind: "genres-enrich",
    params: { track_ids: [101], visible: true },
  });
  observe(0);
  observe(1);
  await vi.advanceTimersByTimeAsync(200);
  expect(api).toHaveBeenCalledTimes(1);
});

it("drops tracks that leave the screen while the runner is busy", async () => {
  vi.mocked(api).mockRejectedValueOnce(new ApiError("Busy", 409));
  render(<Song id={201} />);
  observe(0);
  await vi.advanceTimersByTimeAsync(150);
  observe(0, false);
  await vi.advanceTimersByTimeAsync(1200);
  expect(api).toHaveBeenCalledTimes(1);
});

it("rechecks visibility when an artwork element is replaced", async () => {
  vi.mocked(api).mockResolvedValue({ status: "done" });
  const view = render(<Song id={202} />);
  observe(0);
  view.rerender(<Song id={202} nodeKey="replacement" />);
  await vi.advanceTimersByTimeAsync(150);
  expect(api).not.toHaveBeenCalled();
  observe(1);
  await vi.advanceTimersByTimeAsync(150);
  expect(api).toHaveBeenCalledTimes(1);
});

it("does not submit from a hidden tab and resumes when it becomes visible", async () => {
  const visibility = vi
    .spyOn(document, "visibilityState", "get")
    .mockReturnValue("hidden");
  vi.mocked(api).mockResolvedValue({ status: "done" });
  render(<Song id={301} />);
  observe(0);
  await vi.advanceTimersByTimeAsync(500);
  expect(api).not.toHaveBeenCalled();
  visibility.mockReturnValue("visible");
  document.dispatchEvent(new Event("visibilitychange"));
  await vi.advanceTimersByTimeAsync(150);
  expect(api).toHaveBeenCalledTimes(1);
});

it("waits for an active vocabulary before observing tracks", async () => {
  queryClient.setQueryData(["genres"], { buckets: [] });
  render(<Song id={302} />);
  await vi.advanceTimersByTimeAsync(500);
  expect(observers).toHaveLength(0);
  expect(api).not.toHaveBeenCalled();
});

it("patches nested track caches without changing reviews, pagination or unrelated data", () => {
  const song = { track_id: 401, title: "Song", verdict: "down", score: 2 };
  const page = { items: [song], total: 99, offset: 50 };
  queryClient.setQueryData(["library", "reviewed"], page);
  queryClient.setQueryData(["people", 1], {
    pages: [{ recommendations: page }],
  });
  queryClient.setQueryData(["track", 401], { ...song, review: "down" });
  const unrelated = { playing: true };
  queryClient.setQueryData(["other"], unrelated);
  const tag = { id: 1, label: "House", basis: "contextual_inference" };
  applyGenres([{ track_id: 401, primary_genre: tag }]);
  expect(queryClient.getQueryData(["library", "reviewed"])).toEqual({
    ...page,
    items: [{ ...song, primary_genre: tag }],
  });
  expect(queryClient.getQueryData(["people", 1])).toEqual({
    pages: [
      {
        recommendations: { ...page, items: [{ ...song, primary_genre: tag }] },
      },
    ],
  });
  expect(queryClient.getQueryData(["track", 401])).toEqual({
    ...song,
    review: "down",
    primary_genre: tag,
  });
  expect(queryClient.getQueryData(["other"])).toBe(unrelated);
});

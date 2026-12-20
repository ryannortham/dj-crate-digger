import { QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { act, render, renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
vi.mock("@/components/ui/toast", () => ({
  toast: { add: vi.fn(), update: vi.fn(), close: vi.fn() },
}));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: vi.fn(),
}));
vi.mock("@/lib/download-stream", () => ({ streamDownloads: vi.fn() }));
import { streamDownloads, type DownloadMessage } from "@/lib/download-stream";
import { api, queryClient } from "@/lib/api";
import {
  downloadQuery,
  prefetchDownloads,
  useDownloadProgress,
  useDownloadVisit,
} from "./downloads";
import {
  DownloadsProvider,
  downloadRun,
  submitDownloads,
  mutateDownload,
  type DownloadJob,
} from "./downloads-state";

beforeEach(() => {
  localStorage.clear();
  vi.clearAllMocks();
});

it("coalesces download events during a pending page and refreshes once after it settles", async () => {
  vi.useFakeTimers();
  queryClient.clear();
  let update!: (message: DownloadMessage) => void;
  vi.mocked(streamDownloads).mockImplementation((_cursor, _signal, receive) => {
    update = receive;
    return Promise.resolve();
  });
  let finish!: (n: number) => void;
  const page = new Promise<number>((resolve) => {
    finish = resolve;
  });
  const read = vi.fn().mockReturnValueOnce(page).mockResolvedValue(2);
  const queryKey = ["downloads", "history", ""];
  queryClient.setQueryData(queryKey, 0);
  const observer = new QueryObserver(queryClient, {
    queryKey,
    queryFn: read,
    staleTime: 0,
  });
  const unsubscribe = observer.subscribe(() => {});
  const view = render(
    <QueryClientProvider client={queryClient}>
      <DownloadsProvider>{null}</DownloadsProvider>
    </QueryClientProvider>,
  );
  try {
    await act(async () => {
      for (let i = 0; i < 15; i++) {
        update({ jobs: [], cursor: String(i) });
        await vi.advanceTimersByTimeAsync(100);
      }
    });
    expect(read).toHaveBeenCalledTimes(1);
    finish(1);
    await vi.advanceTimersByTimeAsync(500);
    expect(read).toHaveBeenCalledTimes(2);
    expect(queryClient.getQueryData(queryKey)).toBe(2);
  } finally {
    view.unmount();
    unsubscribe();
    queryClient.clear();
    vi.useRealTimers();
  }
});

it("limits the chosen job and progress disclosure to the current Downloads visit", () => {
  const { result, rerender, unmount } = renderHook(useDownloadVisit, {
    initialProps: true,
  });
  const selection = { scope: "on-deck:", jobId: "job" };
  act(() => {
    result.current.setSelection(selection);
    result.current.setSections([]);
  });
  rerender(true);
  expect(result.current).toMatchObject({ selection, sections: [] });
  rerender(false);
  // A desktop queue request may finish after navigating away.
  act(() => result.current.setSelection(selection));
  rerender(true);
  expect(result.current).toMatchObject({
    selection: null,
    sections: undefined,
  });
  unmount();
});

it("drops an unrelated History selection while keeping active and actionable jobs", () => {
  const saved: DownloadJob = {
    id: "utopia",
    track_id: 1,
    provider: "tidal",
    external_id: "1",
    status: "succeeded",
    stage: "verify_import",
    revision: 1,
    created_at: "2026-11-05T00:00:00Z",
    detail: {},
  };
  const pending: DownloadJob[] = [
    { ...saved, id: "active", status: "running" },
    { ...saved, id: "retry", status: "failed" },
  ];
  const original: { scope: string; history?: DownloadJob[] } = {
    scope: "history:",
    history: [saved],
  };
  const { result, rerender, unmount } = renderHook(
    ({ scope, history }) => {
      const visit = useDownloadVisit(true);
      const progress = useDownloadProgress(
        visit,
        scope,
        history,
        [saved, ...pending],
        false,
      );
      return {
        ...progress,
        select: () =>
          visit.setSelection({ scope, jobId: saved.id, highlighted: saved.id }),
      };
    },
    {
      initialProps: original,
      wrapper: ({ children }) => (
        <QueryClientProvider client={queryClient}>
          {children}
        </QueryClientProvider>
      ),
    },
  );
  for (const destination of [
    { scope: "history:artist=Mirage", history: [{ ...saved, id: "mirage" }] },
    { scope: "history:status=failed", history: [] },
    { scope: "on-deck:" },
    { scope: "history:", history: [] },
  ]) {
    act(result.current.select);
    expect(result.current.shown).toEqual([saved, ...pending]);
    rerender(destination);
    expect(result.current).toMatchObject({
      chosen: null,
      highlighted: undefined,
      shown: pending,
    });
    rerender(original);
    expect(result.current.chosen).toBeNull();
  }
  unmount();
});

function requestKey(index: number) {
  const options = vi.mocked(api).mock.calls[index][1];
  const body = options?.body;
  if (typeof body !== "string")
    throw new Error("Expected a serialised request body");
  return (JSON.parse(body) as { request_key: string }).request_key;
}
it("retains separate keys for concurrent submissions and reuses a lost request", async () => {
  vi.mocked(api)
    .mockRejectedValueOnce(new Error("Disconnected"))
    .mockRejectedValueOnce(new Error("Disconnected"))
    .mockResolvedValueOnce({ items: [] });
  await expect(submitDownloads([1], true)).rejects.toThrow();
  await expect(submitDownloads([2], true)).rejects.toThrow();
  await submitDownloads([1], true);
  expect(requestKey(0)).toBe(requestKey(2));
  expect(requestKey(0)).not.toBe(requestKey(1));
});
it("retains retry keys until the response is reconciled", async () => {
  vi.mocked(api)
    .mockRejectedValueOnce(new Error("Disconnected"))
    .mockResolvedValueOnce({ id: "job" });
  await expect(mutateDownload("job", "retry")).rejects.toThrow();
  await mutateDownload("job", "retry");
  expect(requestKey(0)).toBe(requestKey(1));
  expect(localStorage.getItem("download-mutation:job:retry")).toBeNull();
});

it("uses recorded download receipts to explain each trace stage", () => {
  const job: DownloadJob = {
    id: "one",
    track_id: 1,
    provider: "tidal",
    external_id: "123",
    status: "succeeded",
    stage: "verify_import",
    revision: 12,
    created_at: "2026-11-05T00:00:00Z",
    detail: {
      download: { provider: "tidal" },
      verify_download: {
        size: 8100000,
        duration: 201,
        codec_name: "aac",
        sample_rate: "44100",
      },
      import: {
        path: "/music/Artist - Song.m4a",
        genre: { label: "Drum & Bass" },
        committed: true,
      },
      verify_import: {
        size: 8100000,
        duration: 201,
        codec_name: "aac",
        sample_rate: "44100",
      },
    },
  };
  const stages = downloadRun(job).progress!.stages;
  expect(stages[0].detail).toContain("Tidal · 8.1 MB");
  expect(stages[1].detail).toContain("AAC · 44.1 kHz · 8.1 MB · 3:21");
  expect(stages[2].genre).toBe("Drum & Bass");
  expect(stages[2].detail).toBe("Saved to /music/Artist - Song.m4a");
  expect(stages[3].detail).toContain("Saved file verified");
  const waiting = downloadRun({ ...job, status: "running", detail: {} })
    .progress!.stages;
  expect(waiting[0].detail).toBe("Receiving audio from Tidal.");
  expect(waiting[3].detail).not.toContain("verified");
  const failed = downloadRun({
    ...job,
    stage: "download",
    status: "failed",
    error: "No audio received.",
    detail: {},
  }).progress!.stages[0];
  expect(failed.detail).toBe("No audio received.");
  expect(failed.error).toBeUndefined();
});

it("prefetches 15 downloads initially and requests 25 on continuation", async () => {
  queryClient.clear();
  const firstPage = Array.from({ length: 15 }, (_, index) => ({
    track_id: index + 1,
    artist: "Artist",
    title: `Track ${index + 1}`,
    downloadable: true,
  }));
  vi.mocked(api).mockResolvedValueOnce({ items: firstPage, total: 35 });

  await prefetchDownloads();
  expect(vi.mocked(api)).toHaveBeenCalledWith(
    "/api/downloads?tab=on-deck&limit=15&offset=0&",
  );
  vi.mocked(api).mockReset();
  const options = downloadQuery("on-deck", "");
  vi.mocked(api)
    .mockResolvedValueOnce({ items: firstPage, total: 35 })
    .mockResolvedValueOnce({ items: [], total: 35 });
  await queryClient.fetchInfiniteQuery({
    ...options,
    staleTime: 0,
    pages: 2,
    getNextPageParam: options.getNextPageParam,
  });
  expect(vi.mocked(api)).toHaveBeenCalledWith(
    "/api/downloads?tab=on-deck&limit=25&offset=15&",
  );
});

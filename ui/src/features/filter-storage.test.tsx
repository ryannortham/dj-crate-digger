import type { ReactNode } from "react";
import { cleanup, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it } from "vitest";
import { useArtistFilters } from "./artist-filters";
import { useDownloadFilters } from "./track-filters";
import { useActivityFilters } from "./activity-filters";

beforeEach(() => localStorage.clear());
afterEach(cleanup);
function mount<T>(key: string, saved: unknown, hook: () => T) {
  localStorage.setItem(key, JSON.stringify(saved));
  const client = new QueryClient();
  return renderHook(hook, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}
it("migrates old artist contains filters before case-insensitive deduplication", () => {
  const { result } = mount(
    "artist-directory-filters",
    [
      { kind: "name_contains", value: "House", label: "old name" },
      { kind: "genre_contains", value: "HOUSE", label: "old genre" },
      { kind: "artists", value: "0", label: "Invalid" },
      { kind: "genres", value: "0", label: "Literal genre" },
      { kind: "unknown", value: "1", label: "Invalid" },
      null,
    ],
    () => useArtistFilters(),
  );
  expect(result.current[0]).toEqual([
    { kind: "contains", value: "House", label: "Contains: House" },
    { kind: "genres", value: "0", label: "Literal genre" },
  ]);
});
it("keeps track genre zero and valid verdicts while rejecting malformed saved filters", () => {
  const { result } = mount(
    "track-filters-downloads",
    [
      { kind: "genres", value: "0", label: "Unset" },
      { kind: "genres", value: "0", label: "Duplicate" },
      { kind: "artists", value: "0", label: "Invalid" },
      { kind: "contains", value: "  ", label: "Invalid" },
      { kind: "verdicts", value: "up", label: "Liked" },
      { kind: "verdicts", value: "other", label: "Invalid" },
      { kind: "genres", value: 1, label: "Invalid" },
    ],
    () => useDownloadFilters(),
  );
  expect(result.current[0]).toEqual([
    { kind: "genres", value: "0", label: "Unset" },
    { kind: "verdicts", value: "up", label: "Liked" },
  ]);
});
it("restores outcome filters only for download history", () => {
  const saved = [
    { kind: "outcomes", value: "failed", label: "Old" },
    { kind: "outcomes", value: "unknown", label: "Unknown" },
  ];
  const history = mount("track-filters-download-history", saved, () =>
    useDownloadFilters(true),
  );
  expect(history.result.current[0]).toEqual([
    { kind: "outcomes", value: "failed", label: "Failed" },
  ]);
  const queue = mount("track-filters-downloads", saved, () =>
    useDownloadFilters(),
  );
  expect(queue.result.current[0]).toEqual([]);
});
it("keeps activity filters independent and validates statuses", () => {
  const { result } = mount(
    "activity-filters",
    [
      { kind: "integration", value: "TIDAL", label: "Tidal" },
      { kind: "integration", value: "tidal", label: "Duplicate" },
      { kind: "status", value: "done", label: "Complete" },
      { kind: "status", value: "unknown", label: "Invalid" },
      { kind: "contains", value: "x", label: "Invalid" },
    ],
    () => useActivityFilters(),
  );
  expect(result.current[0]).toEqual([
    { kind: "integration", value: "TIDAL", label: "Tidal" },
    { kind: "status", value: "done", label: "Complete" },
  ]);
});

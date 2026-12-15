import { QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { People, prefetchPeopleDirectory } from "./people";
import { PlaybackProvider } from "./playback";
import type { LibraryState } from "./library";
import { queryClient } from "@/lib/api";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Page, Person } from "@/lib/types";
import { type ReactNode } from "react";

vi.mock("./artwork-loader", () => ({ requestArtwork: vi.fn() }));
vi.mock("./runs", () => ({ useRuns: () => ({ busy: false }) }));

const library = {
  review: vi.fn(),
  clear: vi.fn(),
  pending: new Set<number>(),
  uncertain: new Set<number>(),
} as unknown as LibraryState;
const deck = { source: "fixture", sources: [{}], selectors: [] };
const samplePerson: Person = {
  person_id: 7,
  name: "Bicep",
  collection_tracks: 14,
  tracklists: 6,
  liked_tracks: 4,
  skipped_tracks: 1,
  disliked_tracks: 0,
  genre_tags: ["Breakbeat", "House"],
  affinities: {
    person_id: 7,
    name: "Bicep",
    roles: {
      producer: { value: 0.4, automatic: 0.4, adjustment: 0 },
      selector: { value: 0.2, automatic: 0.2, adjustment: 0 },
    },
    collection_song_count: 14,
    average_plays_per_song: 3.5,
    applied: true,
  },
};

beforeEach(() => {
  const observer = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  vi.stubGlobal("ResizeObserver", observer);
  vi.stubGlobal("IntersectionObserver", observer);
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  localStorage.clear();
  sessionStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function mount(node: ReactNode) {
  return render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <PlaybackProvider track={null} autoplay={0}>
          {node}
        </PlaybackProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

it("renders summary header, genres, affinities and review counts immediately while profile sections load", async () => {
  queryClient.setQueryData(["people", "dj", "[]"], {
    pages: [{ items: [samplePerson], total: 1 } satisfies Page<Person>],
    pageParams: [0],
  });
  const requests: string[] = [];
  vi.stubGlobal("fetch", (path: string) => {
    requests.push(path);
    if (path.startsWith("/api/digs?"))
      return Promise.resolve(Response.json(deck));
    return new Promise<Response>(() => {});
  });
  const onProfile = vi.fn();
  const { container } = mount(
    <People
      filters={[]}
      personId={7}
      onProfile={onProfile}
      play={vi.fn()}
      library={library}
    />,
  );

  expect(
    screen.getByRole("heading", { level: 1, name: "Bicep" }),
  ).toBeVisible();
  const genresRegion = screen.getByRole("region", { name: "Genres" });
  expect(
    Array.from(genresRegion.querySelectorAll("li"), (item) => item.textContent),
  ).toEqual(["Breakbeat", "House"]);
  expect(
    screen.getByRole("meter", { name: "Producer affinity for Bicep" }),
  ).toHaveAttribute("aria-valuenow", "0.4");
  expect(
    screen.getByRole("meter", { name: "Selector affinity for Bicep" }),
  ).toHaveAttribute("aria-valuenow", "0.2");
  expect(
    within(container.querySelector(".profile-facts")!).getByText("4"),
  ).toBeVisible();

  const sectionsStatus = screen.getByRole("status", {
    name: "Loading artist sections",
  });
  expect(sectionsStatus.querySelectorAll(".profile-section")).toHaveLength(3);
  expect(
    container.querySelector(".profile-heading.profile-loading"),
  ).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(onProfile).toHaveBeenCalledWith();
  await waitFor(() =>
    expect(requests.some((path) => path.startsWith("/api/people/7?"))).toBe(
      true,
    ),
  );
});

it("keeps full profile skeleton when summary is absent on direct load", () => {
  vi.stubGlobal("fetch", (path: string) => {
    if (path.startsWith("/api/digs?"))
      return Promise.resolve(Response.json(deck));
    return new Promise<Response>(() => {});
  });
  const { container } = mount(
    <People
      filters={[]}
      personId={7}
      onProfile={vi.fn()}
      play={vi.fn()}
      library={library}
    />,
  );

  expect(
    screen.getByRole("status", { name: "Loading artist profile" }),
  ).toBeInTheDocument();
  expect(
    container.querySelector(".profile-heading.profile-loading"),
  ).not.toBeNull();
});

it("prefetches artist profile on pointerEnter in the directory", async () => {
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (path: string) => {
    requests.push(path);
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    if (path.startsWith("/api/people?"))
      return Response.json({ items: [samplePerson], total: 1 });
    return Response.json({
      ...samplePerson,
      role: "dj",
      collection: { items: [], total: 14 },
      recommendations: { items: [], total: 0 },
      tracklists: { items: [], total: 6 },
    });
  });

  mount(
    <People
      filters={[]}
      onProfile={vi.fn()}
      play={vi.fn()}
      library={library}
    />,
  );

  const artistButton = await screen.findByRole("button", { name: "Bicep" });
  expect(requests.some((path) => path.startsWith("/api/people/7?"))).toBe(
    false,
  );

  fireEvent.pointerEnter(artistButton);
  await waitFor(() =>
    expect(requests.some((path) => path.startsWith("/api/people/7?"))).toBe(
      true,
    ),
  );
});

it("prefetchPeopleDirectory populates the default Artists directory query", async () => {
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (path: string) => {
    requests.push(path);
    return Response.json({ items: [samplePerson], total: 1 });
  });

  await prefetchPeopleDirectory();
  expect(queryClient.getQueryData(["people", "dj", "[]"])).toBeDefined();
  expect(requests).toEqual(["/api/people?role=dj&offset=0&limit=12"]);
});

it("prefetchPeopleDirectory preserves pagination when re-prefetching multi-page data", async () => {
  const secondPerson: Person = {
    ...samplePerson,
    person_id: 8,
    name: "Overmono",
  };
  const observers: ((entries: { isIntersecting: boolean }[]) => void)[] = [];
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(cb: (entries: { isIntersecting: boolean }[]) => void) {
        observers.push(cb);
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.stubGlobal("fetch", async (path: string) => {
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    if (path.includes("offset=1"))
      return Response.json({ items: [secondPerson], total: 2 });
    return Response.json({ items: [samplePerson], total: 2 });
  });

  await prefetchPeopleDirectory();
  mount(
    <People
      filters={[]}
      onProfile={vi.fn()}
      play={vi.fn()}
      library={library}
    />,
  );
  await screen.findByRole("button", { name: "Bicep" });
  observers.forEach((cb) => cb([{ isIntersecting: true }]));
  await screen.findByRole("button", { name: "Overmono" });

  await queryClient.invalidateQueries({ queryKey: ["people", "dj", "[]"] });
  await prefetchPeopleDirectory();
  expect(screen.queryByText(/getNextPageParam/i)).toBeNull();
  await screen.findByRole("button", { name: "Overmono" });
});

it("renders fast artist profile sections before recommendations resolve", async () => {
  let resolveRecs!: (value: Response) => void;
  const pendingRecs = new Promise<Response>((resolve) => {
    resolveRecs = resolve;
  });

  vi.stubGlobal("fetch", async (path: string) => {
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    if (path.startsWith("/api/people/7/recommendations?")) return pendingRecs;
    if (path.startsWith("/api/people/7?")) {
      expect(path).toContain("include_recommendations=false");
      return Response.json({
        ...samplePerson,
        role: "dj",
        recommendations: null,
        collection: {
          items: [
            { track_id: 101, artist: "Bicep", title: "Glue", owned: true },
          ],
          total: 1,
        },
        tracklists: {
          items: [
            {
              tracklist_id: 10,
              title: "Bicep @ Printworks",
              url: "https://example.test/set-10",
              recorded_at: "2026-10-18",
            },
          ],
          total: 1,
        },
      });
    }
    return Response.json({ items: [], total: 0 });
  });

  mount(
    <People
      filters={[]}
      personId={7}
      onProfile={vi.fn()}
      play={vi.fn()}
      library={library}
    />,
  );

  // Header, Collection, and Sets render immediately while Tracks shows its own skeleton.
  await screen.findByRole("heading", { name: "Bicep" });
  expect(screen.getByText("Glue")).toBeTruthy();
  expect(screen.getByText("Bicep @ Printworks")).toBeTruthy();
  expect(screen.getByRole("status", { name: "Loading tracks" })).toBeTruthy();

  resolveRecs(
    Response.json({
      items: [{ track_id: 202, artist: "Bicep", title: "Apricots" }],
      total: 1,
    }),
  );

  await screen.findByText("Apricots");
  expect(screen.queryByRole("status", { name: "Loading tracks" })).toBeNull();
});

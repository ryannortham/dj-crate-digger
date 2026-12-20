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
import { requestArtwork } from "./artwork-loader";
import { PlaybackProvider } from "./playback";
import type { LibraryState } from "./library";
import { queryClient } from "@/lib/api";
import { saveLibraryLocation } from "@/lib/library-location";
import { TooltipProvider } from "@/components/ui/tooltip";
import { toast } from "@/components/ui/toast";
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
      producer: { value: 0.998, automatic: 0.498, adjustment: 0.5 },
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
    screen.getByRole("slider", { name: "Producer trust for Bicep" }),
  ).toHaveAttribute("aria-valuenow", "0.998");
  expect(
    screen.getByRole("slider", { name: "Selector trust for Bicep" }),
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

it("restores Artists after another sidebar view resets the shared viewport", async () => {
  const queryKey = ["people", "dj", "[]"];
  queryClient.setQueryData(queryKey, {
    pages: [{ items: [samplePerson], total: 1 }],
    pageParams: [0],
  });
  vi.stubGlobal("fetch", (path: string) =>
    path.startsWith("/api/digs?")
      ? Promise.resolve(Response.json(deck))
      : new Promise<Response>(() => {}),
  );
  const artists = (
    <main>
      <People
        filters={[]}
        onProfile={vi.fn()}
        play={vi.fn()}
        library={library}
      />
    </main>
  );
  saveLibraryLocation("artists", { scrollTop: 100, count: 1 });
  const first = mount(artists);
  const main = screen.getByRole("main");
  await waitFor(() => expect(main.scrollTop).toBe(100));
  main.scrollTop = 1527;
  fireEvent.scroll(main);
  // A shorter destination shrinks main before passive effect cleanup.
  main.scrollTop = 0;
  first.unmount();
  await queryClient.invalidateQueries({ queryKey, refetchType: "none" });
  mount(artists);
  await waitFor(() => expect(screen.getByRole("main").scrollTop).toBe(1527));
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

it("skips the Tracks request when the resolved role has no tracks, even with owned songs", async () => {
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (path: string) => {
    requests.push(path);
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    if (path.startsWith("/api/people/7?"))
      return Response.json({
        ...samplePerson,
        role: "dj",
        tracks: 0,
        recommendations: null,
        collection: {
          items: [
            { track_id: 101, artist: "Bicep", title: "Glue", owned: true },
          ],
          total: 1,
        },
        tracklists: { items: [], total: 0 },
      });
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
  await screen.findByText("Glue");
  expect(
    screen.getByText("No recommendations or reviewed tracks."),
  ).toBeTruthy();
  expect(screen.queryByRole("status", { name: "Loading tracks" })).toBeNull();
  expect(requests.some((path) => path.includes("/recommendations?"))).toBe(
    false,
  );
});

it("keeps the other artist sections available while recommendations load and retry", async () => {
  let resolveRecs!: (value: Response) => void;
  const pendingRecs = new Promise<Response>((resolve) => {
    resolveRecs = resolve;
  });

  let attempts = 0;
  vi.stubGlobal("fetch", async (path: string) => {
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    if (path.startsWith("/api/people/7/recommendations?")) {
      attempts++;
      if (attempts === 1) return pendingRecs;
      return Response.json({
        items: [{ track_id: 202, artist: "Bicep", title: "Apricots" }],
        total: 1,
      });
    }
    if (path.startsWith("/api/people/7?")) {
      expect(path).toContain("include_recommendations=false");
      return Response.json({
        ...samplePerson,
        role: "dj",
        tracks: 1,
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

  // Only the Tracks section waits for the recommendations request.
  await screen.findByRole("heading", { name: "Bicep" });
  expect(screen.getByText("Glue")).toBeTruthy();
  expect(screen.getByText("Bicep @ Printworks")).toBeTruthy();
  const loading = screen.getByRole("status", { name: "Loading tracks" });
  expect(loading).toBeVisible();
  expect(
    loading
      .closest(".profile-section")
      ?.querySelector('[data-slot="skeleton"]'),
  ).toBeNull();

  resolveRecs(Response.json({}, { status: 502 }));
  const retry = await screen.findByRole("button", { name: "Retry" });
  expect(screen.getByText("Glue")).toBeVisible();
  expect(screen.getByText("Bicep @ Printworks")).toBeVisible();
  fireEvent.click(retry);
  await screen.findByText("Apricots");
  expect(attempts).toBe(2);
  expect(screen.getByRole("button", { name: "Listen · 1" })).toBeVisible();
  expect(screen.queryByRole("status", { name: "Loading tracks" })).toBeNull();
});

it("loads the collapsed artist track count once and waits for expansion to request covers", async () => {
  saveLibraryLocation("artist-7", { sections: [] });
  const items = [{ track_id: 202, artist: "Bicep", title: "Apricots" }];
  let requests = 0;
  vi.stubGlobal("fetch", async (path: string) => {
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    if (path.startsWith("/api/people/7/recommendations?")) {
      requests++;
      return Response.json({ items, total: 1 });
    }
    return Response.json({
      ...samplePerson,
      role: "dj",
      tracks: 1,
      recommendations: null,
      collection: { items: [], total: 0 },
      tracklists: { items: [], total: 0 },
    });
  });
  vi.mocked(requestArtwork).mockClear();
  mount(
    <People
      filters={[]}
      personId={7}
      onProfile={vi.fn()}
      play={vi.fn()}
      library={library}
    />,
  );
  const toggle = await screen.findByRole("button", { name: "Listen · 1" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(requestArtwork).not.toHaveBeenCalledWith(items);
  fireEvent.click(toggle);
  await screen.findByText("Apricots");
  expect(requestArtwork).toHaveBeenCalledWith(items);
  expect(requests).toBe(1);
});

it("renders profile biography as plain text and opens the shared read-more dialog", async () => {
  const biography =
    "A producer and DJ. ".repeat(40) +
    "\n\nA second paragraph. <script>bad()</script>";
  vi.stubGlobal("fetch", async (path: string) => {
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    if (path.startsWith("/api/people/1?")) {
      return Response.json({
        person_id: 1,
        name: "Both",
        role: "dj",
        affinities: {
          person_id: 1,
          name: "Both",
          roles: {
            producer: { value: 0.25, automatic: 0.25, adjustment: 0 },
            selector: { value: -0.2, automatic: -0.2, adjustment: 0 },
          },
          collection_song_count: 6,
          average_plays_per_song: 2,
          applied: false,
        },
        last_played: "2026-10-03",
        last_played_track: {
          track_id: 12,
          artist: "Both",
          title: "Latest collected song",
        },
        genre_tags: ["Dance", "Tech House", "Garage", "Bass House"],
        liked_tracks: 2,
        skipped_tracks: 1,
        disliked_tracks: 0,
        search_waits: [{ source: "Catalogue", until: "2026-10-28T12:00:00Z" }],
        collection: { items: [], total: 6 },
        recommendations: { items: [], total: 3 },
        tracklists: { items: [], total: 4 },
        artwork: [
          {
            provider: "tidal",
            provider_label: "Tidal",
            profile_url: "https://tidal.com/artist/1",
            url: "https://resources.tidal.com/images/profile-fixture.jpg",
            biography,
            biography_source: "Editorial staff",
          },
          {
            provider: "beatport",
            provider_label: "Beatport",
            profile_url: "https://www.beatport.com/artist/both/2",
          },
        ],
      });
    }
    return Response.json({ items: [], total: 0 });
  });

  const { container } = mount(
    <People
      filters={[]}
      personId={1}
      onProfile={vi.fn()}
      play={vi.fn()}
      library={library}
    />,
  );

  await screen.findByRole("heading", { level: 1, name: "Both" });
  expect(
    screen.getByRole("slider", { name: "Producer trust for Both" }),
  ).toHaveAttribute("aria-valuetext", "+0.25");
  expect(
    screen.getByRole("slider", { name: "Selector trust for Both" }),
  ).toHaveAttribute("aria-valuetext", "-0.2");
  expect(screen.getByRole("heading", { name: "Reviews" })).toBeVisible();
  expect(screen.getByRole("heading", { name: "Trust Settings" })).toBeVisible();
  const facts = container.querySelector(".profile-facts")!;
  expect(
    Array.from(facts.querySelectorAll("dt"), (el) => el.textContent),
  ).toEqual(["Liked:", "Passed:", "Disliked:", "Cooldown until:"]);
  expect(
    Array.from(facts.querySelectorAll("dd"), (el) => el.textContent).slice(
      0,
      3,
    ),
  ).toEqual(["2", "1", "0"]);
  expect(
    container.querySelector('time[datetime="2026-10-28T12:00:00Z"]'),
  ).not.toBeNull();
  expect(facts.querySelector("a")).toBeNull();
  expect(document.body).not.toHaveTextContent("Collection:");
  expect(document.body).not.toHaveTextContent("Last Played:");
  expect(document.body).not.toHaveTextContent("Latest collected song");
  expect(document.body).not.toHaveTextContent("Editorial staff");
  expect(document.body).not.toHaveTextContent("average lifetime plays");
  expect(document.body).not.toHaveTextContent("collected recordings");
  expect(container.querySelector(".profile-biography script")).toBeNull();
  expect(screen.getByRole("heading", { name: "Bio" })).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "Read more" }));
  const dialog = await screen.findByRole("dialog");
  expect(
    within(dialog).getByRole("heading", { name: "Bio of Both" }),
  ).toBeVisible();
  expect(
    within(dialog).getByText("A second paragraph. <script>bad()</script>"),
  ).toBeVisible();
  expect(dialog.querySelector("script")).toBeNull();
  fireEvent.keyDown(dialog, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

it("recovers the artist directory in place without leaking backend details", async () => {
  const notify = vi.spyOn(toast, "add");
  let fail = true;
  vi.stubGlobal("fetch", async (path: string) => {
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    if (path.startsWith("/api/people?") && fail) {
      return Response.json(
        { detail: "RuntimeError: /var/tmp/local.sqlite" },
        { status: 502 },
      );
    }
    return Response.json({ items: [], total: 0 });
  });

  mount(
    <People
      filters={[]}
      onProfile={vi.fn()}
      play={vi.fn()}
      library={library}
    />,
  );

  const retry = await screen.findByRole("button", { name: "Retry" });
  expect(retry).toBeVisible();
  expect(document.body).not.toHaveTextContent("local.sqlite");
  expect(notify).not.toHaveBeenCalled();

  fail = false;
  fireEvent.click(retry);
  expect(
    await screen.findByText("Sync your collection to see your artists."),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
});

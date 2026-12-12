import { QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { People } from "./people";
import type { LibraryState } from "./library";
import { api, queryClient } from "@/lib/api";
import { TooltipProvider } from "@/components/ui/tooltip";
import { toast } from "@/components/ui/toast";
import {
  ArtistDirectorySearch,
  useArtistFilters,
  artistFilterParams,
} from "./artist-filters";
import { DigToggle, DigSelectionError, useDigSelection } from "./dig-toggle";
import { ArtistSearch } from "@/components/artist-search";
import { useState, type ReactNode } from "react";

vi.mock("./artwork-loader", () => ({ requestArtwork: vi.fn() }));
vi.mock("./runs", () => ({ useRuns: () => ({ busy: false }) }));

const scroll = HTMLElement.prototype.scrollIntoView;
beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  HTMLElement.prototype.scrollIntoView = vi.fn();
  vi.spyOn(toast, "add").mockReturnValue("message");
  vi.spyOn(toast, "close").mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  queryClient.clear();
  localStorage.clear();
  sessionStorage.clear();
  HTMLElement.prototype.scrollIntoView = scroll;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

function mount(node: ReactNode) {
  return render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>{node}</TooltipProvider>
    </QueryClientProvider>,
  );
}
const person = { person_id: 1, name: "Both" };
function Toggle() {
  const selection = useDigSelection("fixture");
  return (
    <>
      <DigSelectionError selection={selection} />
      <DigToggle person={person} selection={selection} />
    </>
  );
}
it.each([true, false])(
  "reconciles rejected On Deck writes against the server, saved=%s",
  async (saved) => {
    let included = true;
    const writes: string[] = [];
    const snapshot = () => ({
      source: "fixture",
      sources: [{}],
      selectors: [
        { ...person, included, removed: !included, manual: true, sets: [] },
      ],
    });
    vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
      const method = options.method || "GET";
      if (method === "GET") return Response.json(snapshot());
      writes.push(method + " " + path);
      const retry = method === "DELETE" && writes.length === 2;
      if (saved || retry) included = method === "POST";
      return retry
        ? Response.json(snapshot())
        : Response.json({}, { status: 500 });
    });
    mount(<Toggle />);
    const button = screen.getByRole("button");
    await waitFor(() => expect(button).toHaveAttribute("aria-pressed", "true"));
    fireEvent.click(button);
    await waitFor(() => expect(button).toBeEnabled());
    expect(button).toHaveAttribute("aria-pressed", String(!saved));
    if (!saved) {
      expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].description).toContain(
        "Couldn’t remove Both",
      );
      fireEvent.click(button);
      await waitFor(() =>
        expect(button).toHaveAttribute("aria-pressed", "false"),
      );
    }
    fireEvent.click(button);
    await waitFor(() => expect(button).toBeEnabled());
    expect(button).toHaveAttribute("aria-pressed", String(saved));
    if (saved) expect(toast.add).not.toHaveBeenCalled();
    else
      expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].description).toContain(
        "Couldn’t add Both",
      );
    const remove = "DELETE /api/digs/selectors/1?source=fixture";
    expect(writes).toEqual([
      remove,
      ...(saved ? [] : [remove]),
      "POST /api/digs/selectors",
    ]);
  },
);

function Directory() {
  const [chips] = useArtistFilters();
  return (
    <>
      <ArtistDirectorySearch
        filtersOpen
        onToggleFilters={vi.fn()}
        onOpenFilters={vi.fn()}
      />
      <output>{artistFilterParams(chips).toString()}</output>
    </>
  );
}
const candidate = {
  name: "New Artist",
  provider: "tidal",
  external_id: "42",
  provider_label: "Tidal",
  artwork: [
    {
      provider: "tidal",
      url: "https://resources.tidal.com/images/portrait/320x320.jpg",
    },
  ],
};
function directoryRequest(path: string) {
  if (path.includes("filter_options"))
    return Response.json({
      filter_options: {
        artists: [{ id: 1, name: "Both" }],
        genres: ["Deep House"],
      },
    });
  return Response.json({
    items: path.includes("catalogue=false")
      ? [person]
      : [person, { ...candidate, name: "Both" }, candidate],
  });
}
async function settle(ms = 5) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}
it("filters the directory by the saved catalogue ID only after a successful retry", async () => {
  vi.useFakeTimers();
  const writes: unknown[] = [];
  const initial = [
    { kind: "genres", value: "Deep House", label: "Deep House" },
  ];
  localStorage.setItem("artist-directory-filters", JSON.stringify(initial));
  queryClient.setQueryData(["people", "dj", JSON.stringify(initial)], {
    pages: [{ total: 1 }],
  });
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    if (options.method === "POST") {
      writes.push([path, JSON.parse(options.body as string)]);
      return writes.length === 1
        ? Response.json({ detail: "Could not save artist" }, { status: 500 })
        : Response.json({ ...candidate, person_id: 42 }, { status: 201 });
    }
    return directoryRequest(path);
  });
  mount(<Directory />);
  const search = screen.getByRole("combobox", { name: "Search artists" });
  fireEvent.change(search, { target: { value: "New Artist" } });
  await settle(400);
  await settle();
  const add = () => screen.getByRole("option", { name: "Add New Artist" });
  fireEvent.click(add());
  await settle();
  expect(screen.getByRole("alert")).toHaveTextContent(
    "The request could not be completed",
  );
  expect(search).toHaveValue("New Artist");
  expect(add()).toBeEnabled();
  expect(screen.getByRole("status")).toHaveTextContent("genres=Deep+House");
  fireEvent.click(add());
  await settle();
  expect(search).toHaveValue("");
  expect(screen.getByRole("status")).toHaveTextContent("artists=42");
  expect(screen.getByRole("status")).not.toHaveTextContent("genres=");
  const request = [
    "/api/people",
    {
      name: candidate.name,
      provider: "tidal",
      external_id: "42",
      artwork_url: candidate.artwork[0].url,
    },
  ];
  expect(writes).toEqual([request, request]);
});
it("hides catalogue duplicates once results for a stored artist arrive", async () => {
  vi.useFakeTimers();
  queryClient.setQueryData(["people", "dj", "[]"], { pages: [{ total: 1 }] });
  vi.stubGlobal("fetch", async (path: string) => directoryRequest(path));
  mount(<Directory />);
  const input = screen.getByRole("combobox", { name: "Search artists" });
  fireEvent.change(input, { target: { value: "Both" } });
  await settle(400);
  await settle();
  expect(screen.getByRole("option", { name: "Both" })).toBeVisible();
  expect(screen.getByRole("option", { name: "Add New Artist" })).toBeVisible();
  expect(screen.queryByRole("option", { name: "Add Both" })).toBeNull();
});
function Picker({
  add = vi.fn(),
}: {
  add?: (
    person: typeof candidate | { name: string },
    refresh?: boolean,
  ) => boolean;
}) {
  const [text, setText] = useState("");
  return (
    <ArtistSearch
      selected={[]}
      text={text}
      onTextChange={setText}
      add={add}
      disabled={false}
    />
  );
}
it("discards stale artist suggestions after editing and navigating away", async () => {
  vi.useFakeTimers();
  const pending: { query: string; resolve: (r: Response) => void }[] = [];
  vi.stubGlobal(
    "fetch",
    (path: string) =>
      new Promise<Response>((resolve) =>
        pending.push({
          query: new URL(path, location.origin).searchParams.get("query")!,
          resolve,
        }),
      ),
  );
  const view = mount(<Picker />);
  const field = screen.getByRole("combobox");
  function fill(value: string) {
    fireEvent.change(field, { target: { value } });
  }
  fill("First");
  await settle(400);
  expect(screen.getByRole("option", { name: /Add “First”/ })).toBeVisible();
  expect(view.container.querySelector(".dig-search-status")).toHaveTextContent(
    "Searching…",
  );
  expect(view.container.querySelector(".dig-matches")).toHaveAttribute(
    "aria-busy",
    "true",
  );
  fill("Second");
  await settle(400);
  expect(screen.getByRole("option", { name: /Add “Second”/ })).toBeVisible();
  expect(pending.map((p) => p.query)).toEqual([
    "First",
    "First",
    "Second",
    "Second",
  ]);
  const stale = () =>
    Response.json({ items: [{ name: "Wrong old result", person_id: 4 }] });
  pending[0].resolve(stale());
  pending[1].resolve(stale());
  await settle();
  expect(view.container).not.toHaveTextContent("Wrong old result");
  expect(view.container.querySelector(".dig-matches")).toHaveAttribute(
    "aria-busy",
    "true",
  );
  view.rerender(<main>Artists</main>);
  pending[2].resolve(stale());
  pending[3].resolve(stale());
  await settle();
  expect(view.container).toHaveTextContent(/^Artists$/);
});

it.each(["search", "history"])(
  "explains an old %s route without exposing integer validation",
  async (route) => {
    vi.stubGlobal("fetch", async () =>
      Response.json(
        {
          detail: [
            {
              type: "int_parsing",
              loc: ["path", "person_id"],
              msg: "Expected an integer",
            },
          ],
        },
        { status: 422 },
      ),
    );
    await expect(api("/api/people/" + route + "?query=DJ")).rejects.toThrow(
      "Restart Crate Digger to finish this update, then refresh the page.",
    );
  },
);

it.each([true, false])(
  "keeps an exact match open after rejection and deduplicates catalogue names, combined=%s",
  async (combined) => {
    vi.useFakeTimers();
    const local = { name: "Fisher", person_id: 200 };
    const add = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
    vi.stubGlobal("fetch", async (path: string) =>
      Response.json({
        items: path.includes("catalogue=false")
          ? combined
            ? []
            : [local]
          : [
              local,
              { name: "FíSHER", provider: "tidal" },
              { name: "Fisher & Co", provider: "tidal" },
            ],
      }),
    );
    mount(<Picker add={add} />);
    const field = screen.getByRole("combobox");
    fireEvent.change(field, { target: { value: "Fisher" } });
    await settle(400);
    await settle();
    expect(
      screen
        .getAllByRole("option")
        .map((option) => option.getAttribute("aria-label")),
    ).toEqual(["Fisher", "Fisher & Co"]);
    const fisher = screen.getByRole("option", { name: "Fisher" });
    fireEvent.click(fisher);
    await settle();
    expect(add).toHaveBeenCalledWith(local, false);
    expect(field).toHaveValue("Fisher");
    expect(field).toBeEnabled();
    expect(fisher).toBeVisible();
    fireEvent.click(fisher);
    await settle();
    expect(add).toHaveBeenCalledTimes(2);
    expect(field).toHaveValue("");
    expect(screen.queryByRole("option")).toBeNull();
  },
);

function withRatings(person_id: number, name: string) {
  const role = { value: 0, automatic: 0, adjustment: 0 };
  return {
    person_id,
    name,
    affinities: { person_id, name, roles: { producer: role, selector: role } },
  };
}
const emptyPage = { items: [], total: 0 };
function peopleScreen(personId?: number) {
  queryClient.setQueryDefaults(["artwork-people"], {
    queryFn: async () => ({}),
  });
  const onProfile = vi.fn();
  const view = mount(
    <People
      personId={personId}
      filters={[]}
      onProfile={onProfile}
      play={vi.fn()}
      library={{} as LibraryState}
    />,
  );
  return { ...view, onProfile };
}
const deck = {
  source: "fixture",
  sources: [{ name: "fixture" }],
  selectors: [],
};
it.each([[], ["Bass House", "Garage", "House"]].map((genres) => ({ genres })))(
  "keeps cached profile sections and collection tags on a failed refresh, tags=$genres",
  async ({ genres }) => {
    queryClient.setQueryData(
      ["people", 1],
      {
        ...withRatings(1, "Both"),
        role: "dj",
        genre_tags: genres,
        collection: emptyPage,
        recommendations: emptyPage,
        tracklists: emptyPage,
      },
      { updatedAt: Date.now() - 31_000 },
    );
    vi.stubGlobal("fetch", async (path: string) =>
      path.startsWith("/api/digs?")
        ? Response.json(deck)
        : Response.json({ detail: "Unavailable" }, { status: 503 }),
    );
    const { container, onProfile } = peopleScreen(1);
    await waitFor(() =>
      expect(toast.add).toHaveBeenCalledWith(
        expect.objectContaining({ type: "error" }),
      ),
    );
    expect(queryClient.getQueryState(["people", 1])?.status).toBe("error");
    expect(screen.getByRole("heading", { name: "Both" })).toBeVisible();
    expect(container.querySelectorAll(".profile-section")).toHaveLength(3);
    expect(screen.queryByText("No biography")).toBeNull();
    expect(screen.queryByRole("button", { name: "Read more" })).toBeNull();
    const section = screen.queryByRole("region", { name: "Genres" });
    if (genres.length) {
      expect(section?.closest(".profile-details")).toBeTruthy();
      expect(
        Array.from(section!.querySelectorAll("li"), (li) => li.textContent),
      ).toEqual(genres);
    } else expect(section).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(onProfile).toHaveBeenCalledWith();
  },
);
it("preserves the first directory page while retrying only a failed continuation", async () => {
  let intersect: () => void;
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(callback: (entries: { isIntersecting: boolean }[]) => void) {
        intersect = () => callback([{ isIntersecting: true }]);
      }
      observe() {}
      disconnect() {}
    },
  );
  const reads: number[][] = [];
  const items = Array.from({ length: 13 }, (_, i) =>
    withRatings(i + 1, "Person " + (i + 1)),
  );
  vi.stubGlobal("fetch", async (path: string) => {
    if (path.startsWith("/api/digs?")) return Response.json(deck);
    const params = new URL(path, location.origin).searchParams;
    const offset = Number(params.get("offset")),
      limit = Number(params.get("limit"));
    reads.push([offset, limit]);
    if (reads.length === 2) return Response.json({}, { status: 503 });
    return Response.json({
      items: items.slice(offset, offset + limit),
      total: items.length,
    });
  });
  const { container, onProfile } = peopleScreen();
  const cards = () => container.querySelectorAll(".person-row");
  await waitFor(() => expect(cards()).toHaveLength(12));
  act(() => intersect());
  await waitFor(() =>
    expect(toast.add).toHaveBeenCalledWith(
      expect.objectContaining({ type: "error" }),
    ),
  );
  expect(cards()).toHaveLength(12);
  expect(reads).toEqual([
    [0, 12],
    [12, 30],
  ]);
  const action = vi.mocked(toast.add).mock.calls.at(-1)![0].actionProps!;
  act(() => {
    action.onClick!(new MouseEvent("click") as never);
  });
  await waitFor(() => expect(cards()).toHaveLength(13));
  expect(reads).toEqual([
    [0, 12],
    [12, 30],
    [12, 30],
  ]);
  expect(toast.close).toHaveBeenCalledWith("message");
  const last = within(
    container.querySelectorAll<HTMLElement>(".person-row")[12],
  );
  fireEvent.click(last.getByRole("button", { name: "Person 13" }));
  expect(onProfile).toHaveBeenCalledWith(13);
});

it("shares an alternate source across controls without replacing the primary deck", async () => {
  const primary = { ...deck, source: "primary" };
  queryClient.setQueryData(["dig", "primary"], primary);
  const secondary = { ...deck, source: "alternate" };
  const selected = {
    ...secondary,
    selectors: [
      { ...person, included: true, manual: true, removed: false, sets: [] },
    ],
  };
  let saved = false;
  const writes: unknown[] = [];
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    if (options.method === "POST") {
      writes.push([path, JSON.parse(options.body as string)]);
      saved = true;
    } else expect(path).toBe("/api/digs?source=alternate");
    return Response.json(saved ? selected : secondary);
  });
  function LinkedControl() {
    const selection = useDigSelection("alternate");
    return <DigToggle selection={selection} person={person} />;
  }
  mount(
    <>
      <LinkedControl />
      <LinkedControl />
    </>,
  );
  const [first, second] = screen.getAllByRole("button");
  await waitFor(() => expect(first).toBeEnabled());
  expect(second).toHaveAttribute("aria-pressed", "false");
  fireEvent.click(first);
  await waitFor(() => expect(second).toHaveAttribute("aria-pressed", "true"));
  expect(first).toHaveAttribute("aria-pressed", "true");
  expect(writes).toEqual([
    ["/api/digs/selectors", { name: "Both", source: "alternate" }],
  ]);
  expect(queryClient.getQueryData(["dig", "primary"])).toEqual(primary);
  expect(queryClient.getQueryData(["dig", "alternate"])).toEqual(selected);
});

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Toaster } from "@/components/ui/toast";
import { TooltipProvider } from "@/components/ui/tooltip";
import { WorkspacePanel } from "@/components/workspace-panel";
import { useDigVisit } from "@/hooks/use-dig-visit";
import { queryClient } from "@/lib/api";
import { RunsProvider } from "./runs";
import { Dig, prefetchDig } from "./dig";

vi.mock("./artwork-loader", () => ({ requestArtwork: vi.fn() }));

beforeEach(() => {
  queryClient.setQueryDefaults(["artwork-people"], {
    queryFn: async () => ({}),
  });
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("reduced-motion"),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  history.replaceState(null, "", "/?view=dig");
});
afterEach(() => {
  cleanup();
  queryClient.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function selector(
  person_id: number,
  name: string,
  status = "ready",
  manual = false,
) {
  return {
    person_id,
    name,
    status,
    manual,
    included: true,
    removed: false,
    verdict: null as string | null,
    error: "",
    sets:
      status === "ready"
        ? [
            {
              title: name + " @ Club",
              url: "https://example.test/" + person_id,
              tracks: 12,
            },
          ]
        : [],
  };
}
function draft(selectors: ReturnType<typeof selector>[]) {
  return {
    source: "test",
    sources: [{ name: "test", label: "Test source" }],
    exists: true,
    selectors,
    target_count: 1,
    pending: false,
    busy: false,
    can_start: selectors.some((p) => p.status === "ready"),
    set_count: 1,
    selector_count: 1,
  };
}
function TestDig({
  inlineControls,
  onPerson = vi.fn(),
}: {
  inlineControls: boolean;
  onPerson?: (id: number) => void;
}) {
  const visit = useDigVisit(true);
  return (
    <Dig
      visit={visit}
      onPanelHidden={vi.fn()}
      sidebarTarget={null}
      inlineControls={inlineControls}
      openActivity={vi.fn()}
      play={vi.fn()}
      onPresetConsumed={vi.fn()}
      onHistorySelect={vi.fn()}
      onPerson={onPerson}
    />
  );
}
function mount(
  state: ReturnType<typeof draft>,
  handle?: (url: string, options: RequestInit) => Response | undefined,
  inlineControls = true,
) {
  const onPerson = vi.fn();
  const fetch = vi.fn<typeof window.fetch>(async (path, options = {}) => {
    if (typeof path !== "string") throw new Error("Expected an API path");
    const url = path;
    return handle?.(url, options) ?? Response.json(state);
  });
  vi.stubGlobal("fetch", fetch);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <Toaster />
        <RunsProvider onComplete={vi.fn()}>
          <WorkspacePanel>
            <main id="workspace" data-view="dig">
              <TestDig inlineControls={inlineControls} onPerson={onPerson} />
            </main>
          </WorkspacePanel>
        </RunsProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return { ...view, fetch, onPerson };
}

function revealOptions(name: string) {
  fireEvent.click(screen.getByRole("button", { name: `Options for ${name}` }));
}

it("opens artist search in place and restores its trigger without losing a draft", async () => {
  mount(draft([selector(1, "Odd Mob")]), (url) =>
    url.startsWith("/api/people/search")
      ? Response.json({ items: [] })
      : undefined,
  );
  const button = await screen.findByRole("button", { name: "Search artists" });
  const field = () =>
    screen.getByRole("combobox", { name: "Add an artist or DJ" });
  expect(screen.queryByRole("combobox")).toBeNull();
  fireEvent.click(button);
  expect(field()).toHaveFocus();
  fireEvent.change(field(), { target: { value: "Unfinished" } });
  fireEvent.keyDown(field(), { key: "Escape" });
  expect(field()).toHaveAttribute("aria-expanded", "false");
  fireEvent.keyDown(field(), { key: "Escape" });
  await waitFor(() => expect(button).toHaveFocus());
  expect(screen.queryByRole("combobox")).toBeNull();
  fireEvent.click(button);
  expect(field()).toHaveValue("Unfinished");
  fireEvent.click(screen.getByRole("button", { name: "Close search" }));
  await waitFor(() => expect(button).toHaveFocus());
  expect(screen.getByRole("button", { name: "Start dig" })).toBeEnabled();
});

it("opens the same artist search directly from an empty deck", async () => {
  mount(draft([]));
  fireEvent.click(await screen.findByRole("button", { name: "Add artist" }));
  expect(
    screen.getByRole("combobox", { name: "Add an artist or DJ" }),
  ).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "Close search" }));
  expect(screen.getByRole("button", { name: "Add artist" })).toBeVisible();
});

it("explains why Start dig is unavailable with no tracklist source", async () => {
  mount({ ...draft([]), sources: [], source: "" });
  expect(
    await screen.findByRole("button", { name: "Start dig" }),
  ).toBeDisabled();
  expect(
    screen.getByText("Enable a tracklist source to find sets."),
  ).toBeVisible();
  expect(screen.getByRole("region", { name: "Dig summary" })).toHaveTextContent(
    "Artists0Sets0",
  );
});

it.each([
  ["Source challenge", "Test source needs verification", "Verify access"],
  [
    "Source limited due to overuse",
    "Test source is limiting requests",
    "Restore access",
  ],
])(
  "allows immediate retry after %s despite an obsolete pause",
  async (error, message, action) => {
    const state = {
      ...draft([{ ...selector(1, "Blocked selector", "blocked"), error }]),
      blocked_until: "2099-10-23T00:00:00+00:00",
      verification_url: "https://example.test/unblock",
    };
    const { fetch } = mount(state);
    const status = await screen.findByText("Test source");
    expect(status).toHaveTextContent(message);
    expect(screen.getByText("1 artist waiting")).toBeVisible();
    expect(screen.getByRole("button", { name: "Start dig" })).toBeDisabled();
    expect(
      screen.getByRole("region", { name: "Dig summary" }),
    ).toHaveTextContent("Ready0Sets0");
    expect(status.parentElement).not.toHaveAttribute("title");
    expect(screen.getByRole("link", { name: action })).toHaveAttribute(
      "href",
      state.verification_url,
    );
    expect(
      screen.queryByText(/Complete it on the server|Searching is paused/),
    ).toBeNull();
    fireEvent.mouseOver(status);
    expect(screen.queryByRole("tooltip")).toBeNull();
    revealOptions("Blocked selector");
    const retry = screen.getByRole("button", {
      name: "Retry Blocked selector",
    });
    expect(retry).toBeEnabled();
    fireEvent.click(retry);
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        "/api/digs/selectors",
        expect.objectContaining({ method: "POST" }),
      ),
    );
    expect(screen.queryByRole("button", { name: "Refresh sets" })).toBeNull();
  },
);

it("groups verification by source and retries one lookup before requesting more", async () => {
  const blockedArtist = {
    ...selector(1, "A"),
    status: "blocked",
    genre_tags: ["Dance", "Bass House"],
  };
  const state = {
    ...draft([blockedArtist, selector(2, "B", "blocked"), selector(3, "C")]),
    verification_url: "https://example.test/unblock",
  };
  const { fetch } = mount(state);
  await screen.findByText("Test source");
  expect(screen.getAllByRole("link", { name: "Verify access" })).toHaveLength(
    1,
  );
  expect(screen.getByText("2 artists waiting")).toBeVisible();
  expect(screen.getByRole("region", { name: "Dig summary" })).toHaveTextContent(
    "Ready1Sets1",
  );
  expect(screen.getAllByText(/needs verification/i)).toHaveLength(1);
  expect(screen.queryByRole("button", { name: /Retry|Dislike/ })).toBeNull();
  expect(
    within(screen.getByRole("list", { name: "Genres" }))
      .getByText("Bass House")
      .closest("[data-slot=badge]"),
  ).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Remove B from this dig" }),
  ).toBeVisible();
  revealOptions("B");
  expect(screen.getByRole("button", { name: "Retry B" })).toBeEnabled();
  expect(
    screen.getByRole("button", { name: "Remove B from this dig" }),
  ).toBeEnabled();
  expect(screen.getByRole("button", { name: "Dislike B" })).toBeEnabled();
  revealOptions("A");
  expect(screen.queryByText("Previously found sets")).toBeNull();
  expect(screen.queryByRole("link", { name: "A @ Club" })).toBeNull();
  expect(
    screen.getByRole("button", { name: "Start dig" }),
  ).toHaveAccessibleDescription("1 set");
  fireEvent.click(screen.getByRole("button", { name: "Retry A" }));
  await waitFor(() =>
    expect(
      fetch.mock.calls.find(([url]) => url === "/api/digs/selectors")?.[1]
        ?.body,
    ).toContain('"name":"A"'),
  );
});

it("disables Start dig when all deck artists are blocked or failed while keeping actions available", async () => {
  const state = {
    ...draft([
      selector(1, "Artist 1", "failed"),
      selector(2, "Artist 2", "blocked"),
      selector(3, "Artist 3", "blocked"),
    ]),
    verification_url: "https://example.test/unblock",
  };
  mount(state);
  expect(await screen.findByText("2 artists waiting")).toBeVisible();
  expect(screen.getAllByRole("link", { name: "Verify access" })).toHaveLength(
    1,
  );
  expect(screen.getAllByText("Couldn’t check sets")).toHaveLength(1);
  const summary = screen.getByRole("region", { name: "Dig summary" });
  expect(
    within(summary).getByRole("button", { name: "Start dig" }),
  ).toBeDisabled();
  expect(summary).toHaveTextContent("Ready0Sets0");
  expect(screen.queryByRole("button", { name: /Retry/ })).toBeNull();

  const remove = screen.getByRole("button", {
    name: "Remove Artist 2 from this dig",
  });
  expect(remove).toHaveAttribute("aria-pressed", "true");
  expect(remove).toBeEnabled();

  revealOptions("Artist 2");
  expect(screen.getByRole("button", { name: "Retry Artist 2" })).toBeEnabled();
  expect(
    screen.getByRole("button", { name: "Dislike Artist 2" }),
  ).toBeEnabled();
  expect(remove).toBeEnabled();
});

it.each([200, 500])(
  "keeps empty manual results removable after a committed DELETE returns %i",
  async (status) => {
    const empty = selector(2, "Manual empty", "empty", true);
    const state = draft([
      selector(1, "Empty automatic", "empty"),
      empty,
      {
        ...selector(3, "Manual failed", "failed", true),
        error: "Source unavailable",
      },
    ]);
    const { container, fetch } = mount(state, (url, options) => {
      if (
        url === "/api/digs/selectors/2?source=test" &&
        options.method === "DELETE"
      ) {
        empty.removed = true;
        empty.included = false;
        return Response.json(state, { status });
      }
      return undefined;
    });
    expect(await screen.findByText("Couldn’t check sets")).toBeVisible();
    const names = () =>
      Array.from(
        container.querySelectorAll(".dig-selector .dig-person-name"),
        (e) => e.textContent,
      );
    expect(names()).toEqual(["Manual empty", "Manual failed"]);
    revealOptions("Manual failed");
    expect(
      screen.getByRole("button", { name: "Retry Manual failed" }),
    ).toBeEnabled();
    expect(screen.getByRole("button", { name: "Start dig" })).toBeDisabled();
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
    fetch.mockClear();

    fireEvent.click(
      screen.getByRole("button", { name: "Remove Manual empty from this dig" }),
    );
    await waitFor(() => expect(names()).toEqual(["Manual failed"]));
    expect(empty).toMatchObject({ removed: true, verdict: null });
    const writes = fetch.mock.calls.filter(
      ([, options]) =>
        options?.method === "DELETE" || options?.method === "POST",
    );
    expect(writes).toEqual([
      [
        "/api/digs/selectors/2?source=test",
        expect.objectContaining({ method: "DELETE" }),
      ],
    ]);
    if (status === 500) {
      expect(fetch.mock.calls.map(([url]) => url)).toContain(
        "/api/digs?source=test",
      );
    }
    expect(
      document.querySelector('[data-slot="toast"][data-type="error"]'),
    ).toBeNull();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  },
);

it.each([true, false])(
  "removes a ready artist without submitting a review (inline controls %s)",
  async (inlineControls) => {
    const artist = selector(1, "Odd Mob");
    const { fetch } = mount(
      draft([artist]),
      (url, options) => {
        if (
          url === "/api/digs/selectors/1?source=test" &&
          options.method === "DELETE"
        ) {
          artist.removed = true;
          artist.included = false;
        }
        return undefined;
      },
      inlineControls,
    );

    fireEvent.click(
      await screen.findByRole("button", { name: /^Remove Odd Mob/ }),
    );
    await waitFor(() => expect(artist.removed).toBe(true));
    expect(
      fetch.mock.calls.filter(([, options]) => options?.method === "POST"),
    ).toEqual([]);
  },
);

it("shows only set counts and keeps artist actions and scroll across tabs and Back", async () => {
  const historyKey = ["search-history", "test", "[]"];
  const empty = { items: [], total: 0 };
  queryClient.setQueryDefaults(historyKey, { queryFn: async () => empty });
  queryClient.setQueryData(historyKey, { pages: [empty], pageParams: [0] });
  const artist = selector(1, "Odd Mob");
  artist.sets.push({
    title: "Odd Mob @ Warehouse",
    url: "https://example.test/warehouse",
    tracks: 18,
  });
  mount({
    ...draft([artist, selector(2, "Empty", "empty", true)]),
    set_count: 2,
  });
  const main = screen.getByRole("main");
  expect(await screen.findByText("0 sets")).toBeVisible();
  expect(screen.getAllByRole("article")[0]).toHaveTextContent("2 sets");
  expect(screen.queryByText(/Odd Mob @/)).toBeNull();
  revealOptions("Odd Mob");
  const actions = () => screen.getByRole("button", { name: "Dislike Odd Mob" });
  expect(actions()).toBeVisible();
  expect(screen.queryByText(/Odd Mob @/)).toBeNull();
  expect(screen.queryByRole("link", { name: /Odd Mob @/ })).toBeNull();
  const tab = (name: string) =>
    fireEvent.keyDown(screen.getByRole("tab", { name }), { key: "Enter" });
  const back = (path: string) => {
    history.replaceState(null, "", path);
    fireEvent.popState(window);
  };
  main.scrollTop = 310;
  tab("History");
  expect(
    screen.getByText("Your completed digs will appear here."),
  ).toBeVisible();
  main.scrollTop = 0;
  back("/?view=dig");
  expect(actions()).toBeVisible();
  expect(main.scrollTop).toBe(310);
  main.scrollTop = 470;
  back("/?view=dig&tab=history");
  expect(
    screen.getByText("Your completed digs will appear here."),
  ).toBeVisible();
  main.scrollTop = 0;
  tab("On Deck");
  expect(actions()).toBeVisible();
  expect(main.scrollTop).toBe(470);
});

it("keeps an imported selection read-only while allowing a single retry", async () => {
  const state = { ...draft([selector(1, "Odd Mob")]), imported: true };
  const { fetch } = mount(state, (url) =>
    url === "/api/runs"
      ? Response.json({ id: 1, kind: "digs-start", status: "failed" })
      : undefined,
  );
  const retry = await screen.findByRole("button", { name: "Start dig" });
  expect(retry).toBeEnabled();
  expect(within(screen.getByRole("article")).getByText("1 set")).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Options for Odd Mob" }),
  ).toBeNull();
  expect(screen.getByRole("button", { name: "Search artists" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: /^Remove Odd Mob/ })).toBeNull();
  act(() => {
    retry.click();
    retry.click();
  });
  expect(
    await screen.findByRole("button", { name: "Start dig" }),
  ).toBeEnabled();
  expect(
    fetch.mock.calls.filter(
      ([url, options]) => url === "/api/runs" && options?.method === "POST",
    ),
  ).toHaveLength(1);
});

it.each(["rejected", "failed", "blocked"])(
  "lets the owner edit and retry after a %s dig",
  async (status) => {
    const { fetch } = mount(draft([selector(1, "Odd Mob")]), (url, options) => {
      if (url !== "/api/runs" || options.method !== "POST") return undefined;
      return status === "rejected"
        ? Response.json({}, { status: 500 })
        : Response.json({ id: 1, kind: "digs-start", status });
    });
    const start = await screen.findByRole("button", { name: "Start dig" });
    fireEvent.click(start);
    expect(start).not.toBeInTheDocument();
    await screen.findByRole("button", { name: "Start dig" });
    fireEvent.click(
      screen.getByRole("button", { name: "Options for Odd Mob" }),
    );
    expect(
      await screen.findByRole("button", {
        name: "Remove Odd Mob from this dig",
      }),
    ).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Search artists" }),
    ).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Start dig" }));
    await waitFor(() =>
      expect(
        fetch.mock.calls.filter(
          ([url, options]) => url === "/api/runs" && options?.method === "POST",
        ),
      ).toHaveLength(2),
    );
  },
);

it("reconciles a lost negative review response without offering a second verdict", async () => {
  const row = selector(1, "Odd Mob");
  const { container, fetch } = mount(draft([row]), (url, options) => {
    if (
      url === "/api/digs/selectors/1/review?source=test" &&
      options.method === "POST"
    ) {
      row.verdict = (
        JSON.parse(options.body as string) as { verdict: string }
      ).verdict;
      row.included = false;
      return new Response("{}", { status: 500 });
    }
    return undefined;
  });
  const options = await screen.findByRole("button", {
    name: "Options for Odd Mob",
  });
  expect(screen.queryByRole("button", { name: "Dislike Odd Mob" })).toBeNull();
  fireEvent.click(options);
  const remove = screen.getByRole("button", { name: "Dislike Odd Mob" });
  fireEvent.click(remove);
  await waitFor(() =>
    expect(container.querySelector(".dig-selector")).toBeNull(),
  );
  expect(row.verdict).toBe("down");
  expect(fetch.mock.calls.map(([url]) => url)).toContain(
    "/api/digs?source=test",
  );
  expect(
    screen.queryByRole("button", { name: /Undo|Like Odd Mob|Dislike Odd Mob/ }),
  ).toBeNull();
  expect(
    document.querySelector('[data-slot="toast"][data-type="error"]'),
  ).toBeNull();
});

it.each([false, true])(
  "prepares once across re-opening a draft (exists %s)",
  async (exists) => {
    const saved = exists
      ? ["blocked", "failed", "ready", "empty"].map((status, index) => ({
          ...selector(index + 1, "Saved " + status, status, true),
          checked_at: "2000-01-01",
          error: "Previous error",
        }))
      : [];
    const original = structuredClone(saved);
    const state = { ...draft(saved), exists };
    const posts: unknown[] = [];
    function handle(url: string, options: RequestInit) {
      if (options.method === "POST") {
        posts.push([url, JSON.parse(options.body as string)]);
        if (url === "/api/digs/prepare") {
          state.selectors.push(selector(5, "Next selector"));
          state.exists = true;
        }
      }
      return undefined;
    }
    const first = mount(state, handle);
    await screen.findByText("Next selector");
    first.unmount();
    queryClient.clear();
    const next = mount(state, handle);
    await screen.findByText("Next selector");
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
    expect(
      Array.from(
        next.container.querySelectorAll(".dig-person-name"),
        (n) => n.textContent,
      ),
    ).toEqual([...original.map((p) => p.name), "Next selector"]);
    expect(state.selectors.slice(0, -1)).toEqual(original);
    expect(posts).toEqual([
      ["/api/digs/prepare", { source: "test", refresh: false }],
    ]);
  },
);

it("polls only the current batch and fills vacancies without remounting ready cards", async () => {
  vi.useFakeTimers();
  const first = {
    ...selector(1, "First selector", "preparing"),
    in_batch: true,
  };
  const second = {
    ...selector(2, "Second selector", "queued"),
    in_batch: true,
  };
  const third = { ...selector(3, "Third selector", "queued"), in_batch: false };
  const reserve = {
    ...selector(4, "Reserve selector", "queued"),
    in_batch: false,
  };
  const state = {
    ...draft([first, second, third, reserve]),
    target_count: 2,
    pending: true,
    busy: true,
  };
  const view = mount(state);
  const advance = async (ms: number) => {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
  };
  await advance(10);
  const cards = () => [...view.container.querySelectorAll(".dig-selector")];
  const names = () =>
    cards().map((card) => card.querySelector(".dig-person-name")?.textContent);
  const preparing = () => screen.queryAllByText("Finding sets…");
  const start = () => screen.getByRole("button", { name: "Start dig" });
  expect(names()).toEqual(["First selector", "Second selector"]);
  const original = cards()[0];
  expect(preparing()).toHaveLength(2);
  expect(preparing()[0]).toBeVisible();
  expect(screen.queryByText(/No sets available/)).toBeNull();
  expect(screen.getByRole("button", { name: "Search artists" })).toBeEnabled();
  revealOptions("Second selector");
  expect(
    screen.getByRole("button", {
      name: "Remove Second selector from this dig",
    }),
  ).toBeEnabled();
  expect(start()).toBeDisabled();

  Object.assign(first, selector(1, "First selector"));
  second.status = "preparing";
  state.can_start = true;
  await advance(1000);
  expect(cards()).toHaveLength(2);
  expect(cards()[0]).toHaveTextContent("1 set");
  expect(screen.queryByText("First selector @ Club")).toBeNull();
  expect(preparing()).toHaveLength(1);
  expect(start()).toBeEnabled();

  Object.assign(second, { status: "empty", in_batch: false });
  Object.assign(third, { status: "preparing", in_batch: true });
  await advance(1000);
  expect(names()).toEqual(["First selector", "Third selector"]);
  expect(cards()[0]).toBe(original);
  expect(cards()[1]).toHaveTextContent("Finding sets…");

  Object.assign(third, selector(3, "Third selector"));
  state.pending = state.busy = false;
  await advance(1000);
  expect(cards()[0]).toBe(original);
  expect(preparing()).toHaveLength(0);
  expect(cards()[1]).toHaveTextContent("1 set");
  expect(screen.queryByText("Third selector @ Club")).toBeNull();
  view.unmount();
  queryClient.clear();
  const reopened = mount(state);
  await advance(10);
  expect(reopened.container.querySelectorAll(".dig-selector")).toHaveLength(2);
  expect(
    reopened.container.querySelectorAll(".dig-selector")[1],
  ).toHaveTextContent("1 set");
  expect(screen.queryByText("Third selector @ Club")).toBeNull();
  expect(
    reopened.fetch.mock.calls.some(([, options]) => options?.method === "POST"),
  ).toBe(false);
});

it("keeps a pending manual selector outside the automatic batch and shows its count and genres in place", async () => {
  const manual = {
    ...selector(2, "New selector", "preparing", true),
    genre_tags: ["Dance", "Bass House", "Garage"],
    in_batch: false,
  };
  const state = {
    ...draft([selector(1, "Ready"), manual]),
    pending: true,
    busy: true,
  };
  const { container, fetch } = mount(state);
  const pending = await screen.findByText("Finding sets…");
  const card = pending.closest(".dig-selector");
  expect(card).toBe(container.querySelector('[data-person-id="2"]'));
  const genres = screen.getByRole("list", { name: "Genres" });
  for (const tag of manual.genre_tags)
    expect(within(genres).getByText(tag)).toBeVisible();
  expect(screen.getByRole("button", { name: "Start dig" })).toBeEnabled();
  revealOptions("Ready");
  expect(
    screen.getByRole("button", { name: "Remove Ready from this dig" }),
  ).toBeEnabled();
  expect(screen.getByRole("button", { name: "Search artists" })).toBeEnabled();

  Object.assign(manual, selector(2, "New selector", "ready", true));
  state.pending = state.busy = false;
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["dig"] });
  });
  await waitFor(() => expect(card).toHaveTextContent("1 set"));
  expect(within(genres).getAllByRole("listitem")).toHaveLength(
    manual.genre_tags.length,
  );
  expect(screen.queryByText("New selector @ Club")).toBeNull();
  expect(screen.queryByText("Finding sets…")).toBeNull();
  expect(
    fetch.mock.calls.some(([, options]) => options?.method === "POST"),
  ).toBe(false);
});

it("keeps the Dig tabs mounted and focused when the loading controls resolve", async () => {
  let resolveDig!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => {
    resolveDig = resolve;
  });
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof window.fetch>((path) =>
      typeof path === "string" && path.startsWith("/api/digs?")
        ? pending
        : Promise.resolve(Response.json({ items: [], total: 0 })),
    ),
  );
  const { container } = render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <Toaster />
        <RunsProvider onComplete={vi.fn()}>
          <WorkspacePanel>
            <main id="workspace" data-view="dig">
              <TestDig inlineControls={false} />
            </main>
          </WorkspacePanel>
        </RunsProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );

  expect(screen.getByRole("heading", { name: "On Deck" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "On Deck" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(screen.getByRole("tab", { name: "History" })).toHaveAttribute(
    "aria-selected",
    "false",
  );
  expect(
    screen.getByRole("status", { name: "Loading your next dig…" }),
  ).toBeVisible();
  expect(container.querySelector(".dig-selectors.dig-grid")).toBeNull();
  expect(container.querySelector("[data-list-loading] span")).toBeVisible();
  expect(
    container.querySelector("[data-page-loading] [data-list-loading]"),
  ).toBeNull();

  const historyTab = screen.getByRole("tab", { name: "History" });
  fireEvent.keyDown(historyTab, { key: "Enter" });
  historyTab.focus();
  expect(screen.getByRole("heading", { name: "History" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "History" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(
    screen.getByRole("status", { name: "Loading dig history…" }),
  ).toBeVisible();
  expect(container.querySelector(".dig-history-list")).toBeNull();

  resolveDig(Response.json(draft([selector(1, "Odd Mob")])));
  await waitFor(() =>
    expect(
      screen.queryByRole("status", { name: "Loading dig history…" }),
    ).toBeNull(),
  );
  expect(screen.getByRole("tab", { name: "History" })).toBe(historyTab);
  expect(historyTab).toHaveFocus();
  expect(historyTab).toHaveAttribute("aria-selected", "true");
});

it("prefetches the dig query under the same key used by Dig", async () => {
  const state = draft([selector(1, "Odd Mob")]);
  const fetch = vi.fn<typeof window.fetch>(async () => Response.json(state));
  vi.stubGlobal("fetch", fetch);

  await prefetchDig();
  expect(fetch).toHaveBeenCalledWith("/api/digs?", expect.any(Object));
  expect(queryClient.getQueryData(["dig", ""])).toEqual(state);

  await prefetchDig("test");
  expect(fetch).toHaveBeenCalledWith(
    "/api/digs?source=test",
    expect.any(Object),
  );
  expect(queryClient.getQueryData(["dig", "test"])).toEqual(state);
});

it("keeps Start dig enabled when background enrichment or downloads run during restore", async () => {
  const state = {
    ...draft([selector(1, "Odd Mob")]),
    busy: true,
    pending: false,
  };
  mount(state, (url) =>
    url === "/api/runs"
      ? Response.json([
          {
            id: 10,
            kind: "artwork-enrich",
            params: { track_ids: [6256] },
            status: "running",
          },
          {
            id: 9,
            kind: "downloads-add",
            params: { download_id: 3 },
            status: "running",
          },
        ])
      : undefined,
  );
  const start = await screen.findByRole("button", { name: "Start dig" });
  expect(start).toBeEnabled();
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: /Task in progress|Digging/ }),
    ).toBeNull(),
  );
});

it("releases activeDraft if a non-dig run completes instead of a dig", async () => {
  const state = draft([selector(1, "Odd Mob")]);
  mount(state, (url, options) =>
    url === "/api/runs" && options.method === "POST"
      ? Response.json({ id: 5, kind: "artwork-enrich", status: "done" })
      : undefined,
  );
  const start = await screen.findByRole("button", { name: "Start dig" });
  fireEvent.click(start);
  expect(
    await screen.findByRole("button", { name: "Start dig" }),
  ).toBeEnabled();
});

it.each([true, false])(
  "opens the artist profile from On Deck (inline controls %s)",
  async (inlineControls) => {
    const artist = selector(7, "Odd Mob");
    const profile = { person_id: 7, name: "Odd Mob", role: "dj" };
    const { onPerson } = mount(
      draft([artist]),
      (url) =>
        url.startsWith("/api/people/7?") ? Response.json(profile) : undefined,
      inlineControls,
    );
    const link = await screen.findByRole("link", { name: artist.name });
    expect(link).toHaveAttribute("href", "?view=people&person=7");
    if (inlineControls) fireEvent.focus(link);
    else fireEvent.pointerEnter(link);
    await waitFor(() =>
      expect(queryClient.getQueryData(["people", 7])).toEqual(profile),
    );
    expect(onPerson).not.toHaveBeenCalled();
    fireEvent.click(link);
    expect(onPerson).toHaveBeenCalledWith(7);
  },
);

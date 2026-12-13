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
import { queryClient } from "@/lib/api";
import { RunsProvider } from "./runs";
import { Dig } from "./dig";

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
function mount(
  state: ReturnType<typeof draft>,
  handle?: (url: string, options: RequestInit) => Response | undefined,
) {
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
            <Dig
              onPanelHidden={vi.fn()}
              sidebarTarget={null}
              inlineControls
              openActivity={vi.fn()}
              play={vi.fn()}
              onPresetConsumed={vi.fn()}
              onHistorySelect={vi.fn()}
              onPerson={vi.fn()}
            />
          </WorkspacePanel>
        </RunsProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return { ...view, fetch };
}

it.each([
  [
    "Source challenge",
    "The source requires verification. Restore access, then retry.",
  ],
  [
    "Source limited due to overuse",
    "The source has limited this connection due to overuse. Restore access before retrying.",
  ],
])(
  "allows immediate retry after %s despite an obsolete pause",
  async (error, message) => {
    const state = {
      ...draft([{ ...selector(1, "Blocked selector", "blocked"), error }]),
      blocked_until: "2099-10-23T00:00:00+00:00",
      verification_url: "https://example.test/unblock",
    };
    const { fetch } = mount(state);
    const status = await screen.findByText(
      (_, element) =>
        element?.tagName === "P" && !!element.textContent?.includes(message),
    );
    expect(status.parentElement).not.toHaveAttribute("title");
    expect(
      screen.getByRole("link", { name: "Restore access" }),
    ).toHaveAttribute("href", state.verification_url);
    expect(
      screen.queryByText(/Complete it on the server|Searching is paused/),
    ).toBeNull();
    fireEvent.mouseOver(status);
    expect(screen.queryByRole("tooltip")).toBeNull();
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
  const state = {
    ...draft([
      selector(1, "A", "blocked"),
      selector(2, "B", "blocked"),
      selector(3, "C"),
    ]),
    verification_url: "https://example.test/unblock",
  };
  const { fetch } = mount(state);
  await screen.findByText("Test source needs verification");
  expect(screen.getAllByRole("link", { name: "Restore access" })).toHaveLength(
    1,
  );
  expect(screen.getByText(/2 artists are waiting/)).toBeVisible();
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
    expect(
      await screen.findByText("Couldn’t check sets. Please try again."),
    ).toBeVisible();
    const names = () =>
      Array.from(
        container.querySelectorAll(".dig-selector-heading strong"),
        (e) => e.textContent,
      );
    expect(names()).toEqual(["Manual empty", "Manual failed"]);
    expect(screen.getByRole("button", { name: "Retry" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Start dig" })).toBeDisabled();
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
    fetch.mockClear();
    fireEvent.click(
      screen.getByRole("button", { name: "Remove Manual empty" }),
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
  const remove = await screen.findByRole("button", { name: "Dislike Odd Mob" });
  expect(
    within(remove.closest(".review-actions") as HTMLElement).getAllByRole(
      "button",
    ),
  ).toEqual([remove]);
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
  const spinners = () => view.container.querySelectorAll(".dig-set-spinner");
  const start = () => screen.getByRole("button", { name: "Start dig" });
  expect(names()).toEqual(["First selector", "Second selector"]);
  const original = cards()[0];
  expect(spinners()).toHaveLength(2);
  expect(spinners()[0]).toBeVisible();
  expect(screen.queryByText(/No sets available/)).toBeNull();
  expect(screen.getByRole("button", { name: "Add artist" })).toBeEnabled();
  expect(
    screen.getByRole("button", { name: "Dislike Second selector" }),
  ).toBeEnabled();
  expect(start()).toBeDisabled();

  Object.assign(first, selector(1, "First selector"));
  second.status = "preparing";
  state.can_start = true;
  await advance(1000);
  expect(cards()).toHaveLength(2);
  expect(
    screen.getByRole("link", { name: "First selector @ Club" }),
  ).toBeVisible();
  expect(spinners()).toHaveLength(1);
  expect(start()).toBeEnabled();

  Object.assign(second, { status: "empty", in_batch: false });
  Object.assign(third, { status: "preparing", in_batch: true });
  await advance(1000);
  expect(names()).toEqual(["First selector", "Third selector"]);
  expect(cards()[0]).toBe(original);
  expect(cards()[1].querySelector(".dig-set-spinner")).toBeVisible();

  Object.assign(third, selector(3, "Third selector"));
  state.pending = state.busy = false;
  await advance(1000);
  expect(cards()[0]).toBe(original);
  expect(spinners()).toHaveLength(0);
  expect(
    screen.getByRole("link", { name: "Third selector @ Club" }),
  ).toBeVisible();
  view.unmount();
  queryClient.clear();
  const reopened = mount(state);
  await advance(10);
  expect(reopened.container.querySelectorAll(".dig-selector")).toHaveLength(2);
  expect(
    screen.getByRole("link", { name: "Third selector @ Club" }),
  ).toBeVisible();
  expect(
    reopened.fetch.mock.calls.some(([, options]) => options?.method === "POST"),
  ).toBe(false);
});

it("keeps a pending manual selector outside the automatic batch and shows its tagged sets in place", async () => {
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
  const tags = await screen.findByRole("list", { name: "Genres" });
  expect(
    within(tags)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(manual.genre_tags);
  expect(screen.queryByRole("heading", { name: "Genres" })).toBeNull();
  expect(tags.closest(".dig-selector-sets")).not.toBeNull();
  const card = tags.closest(".dig-selector");
  expect(card?.querySelector(".dig-set-spinner")).toBeVisible();
  expect(
    container.querySelector('[data-person-id="1"] .dig-selector-genres'),
  ).toBeNull();
  expect(screen.queryByText("Finding sets…")).toBeNull();
  expect(screen.getByRole("button", { name: "Start dig" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Dislike Ready" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Add artist" })).toBeEnabled();

  Object.assign(manual, selector(2, "New selector", "ready", true));
  state.pending = state.busy = false;
  await act(async () => {
    await queryClient.refetchQueries({ queryKey: ["dig"] });
  });
  const link = await screen.findByRole("link", { name: "New selector @ Club" });
  expect(link.closest(".dig-selector")).toBe(card);
  expect(card?.querySelector(".dig-set-spinner")).toBeNull();
  expect(
    fetch.mock.calls.some(([, options]) => options?.method === "POST"),
  ).toBe(false);
});

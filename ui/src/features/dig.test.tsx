import {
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
    const status = await screen.findByText(message);
    expect(status.parentElement).not.toHaveAttribute("title");
    expect(
      screen.getByRole("link", { name: "Restore access" }),
    ).toHaveAttribute("href", state.verification_url);
    expect(
      screen.queryByText(/Complete it on the server|Searching is paused/),
    ).toBeNull();
    fireEvent.mouseOver(status);
    expect(screen.queryByRole("tooltip")).toBeNull();
    const retry = screen.getByRole("button", { name: "Retry" });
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

it("keeps empty manual results removable and failed ones retryable", async () => {
  const empty = selector(2, "Manual empty", "empty", true);
  const state = draft([
    selector(1, "Empty automatic", "empty"),
    empty,
    {
      ...selector(3, "Manual failed", "failed", true),
      error: "Source unavailable",
    },
  ]);
  const { container } = mount(state, (url, options) => {
    if (
      url === "/api/digs/selectors/2?source=test" &&
      options.method === "DELETE"
    ) {
      empty.removed = true;
      empty.included = false;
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
  fireEvent.click(screen.getByRole("button", { name: "Remove Manual empty" }));
  await waitFor(() => expect(names()).toEqual(["Manual failed"]));
  expect(empty).toMatchObject({ removed: true, verdict: null });
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
});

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
  const remove = await screen.findByRole("button", { name: "Remove Odd Mob" });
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

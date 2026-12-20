import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { toast } from "@/components/ui/toast";
import { queryClient } from "@/lib/api";
import { useMobile } from "@/hooks/use-mobile";
import { Activity } from "./activity";
import { RunsProvider } from "./runs";

vi.mock("@/hooks/use-mobile", () => ({ useMobile: vi.fn(() => true) }));

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});

function mount(onConnections = vi.fn()) {
  return render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <RunsProvider onComplete={vi.fn()}>
          <Activity onConnections={onConnections} />
        </RunsProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.mocked(useMobile).mockReset();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("opens expired diagnostics on demand without repeating a login", async () => {
  const run = {
    id: 42,
    kind: "integrations-login",
    params: { name: "catalogue", token: "[redacted]" },
    status: "failed",
    started_at: "2026-10-26T00:00:00Z",
    finished_at: "2026-10-26T00:05:00Z",
    error: "ParserError: model response invalid",
    result: { status: "partial", diagnostic_marker: "Stored result survives" },
    event_history: "expired",
    events: [],
  };
  const fetch = vi.fn<typeof window.fetch>(async (path) =>
    Response.json(
      path === "/api/runs" ? [run] : path === "/api/runs/42" ? run : [],
    ),
  );
  vi.stubGlobal("fetch", fetch);
  const onConnections = vi.fn();
  const { container } = mount(onConnections);
  const control = await screen.findByRole("button", {
    name: /Details for Connect account · catalogue/,
  });
  expect(control).toHaveAttribute("data-mobile-trigger");
  expect(control.closest('[data-mobile-panel="list"]')).toBeInTheDocument();
  expect(control).toHaveAccessibleDescription(/Incomplete/);
  expect(fetch.mock.calls.flatMap(([url]) => url)).not.toContain(
    "/api/runs/42",
  );
  fireEvent.click(control);
  await screen.findByText(/Saved events have expired/);
  const saved = container.querySelector(".saved-progress");
  expect(saved).toHaveTextContent("#42 · integrations-login");
  expect(saved).toHaveTextContent("Duration: 5m 0s");
  fireEvent.click(screen.getByRole("button", { name: "Result" }));
  expect(saved).toHaveTextContent("Stored result survives");
  fireEvent.click(screen.getByRole("button", { name: "Error" }));
  expect(saved).toHaveTextContent("ParserError: model response invalid");
  fireEvent.click(screen.getByRole("button", { name: "Parameters" }));
  expect(saved).toHaveTextContent("[redacted]");
  fireEvent.click(screen.getByRole("button", { name: "Open Connections" }));
  expect(onConnections).toHaveBeenCalledTimes(1);
  expect(
    fetch.mock.calls
      .filter(([url]) => typeof url === "string" && url.startsWith("/api/runs"))
      .map(([url, options]) => [url, options?.method ?? "GET"]),
  ).toEqual([
    ["/api/runs", "GET"],
    ["/api/runs/42", "GET"],
  ]);
});

it("opens stored progress safely as literal text without starting a run", async () => {
  vi.mocked(useMobile).mockReturnValue(false);
  const run = {
    id: 7,
    kind: "tracklists-fetch",
    params: {},
    status: "failed",
    started_at: "2026-10-26T00:00:00Z",
    finished_at: "2026-10-26T00:00:05Z",
    error: "Source unavailable",
    result: null,
    event_history: "available",
    events: [
      {
        sequence: 1,
        event: "set_loading",
        elapsed: 3.5,
        line: '<img src=x onerror="window.progressExecuted=true"> source page',
        data: {},
      },
    ],
  };
  const fetch = vi.fn<typeof window.fetch>(async (path) =>
    Response.json(
      path === "/api/runs" ? [run] : path === "/api/runs/7" ? run : [],
    ),
  );
  vi.stubGlobal("fetch", fetch);

  const { container } = mount();

  const loading = screen.getByRole("status", { name: "Loading logs…" });
  expect(loading.querySelector('[data-slot="skeleton"]')).toBeVisible();
  expect(await screen.findByText("Source unavailable")).toBeVisible();
  expect(loading).not.toBeInTheDocument();
  const trigger = screen.getByRole("button", {
    name: "Details for Find tracklists",
  });
  expect(trigger).toHaveAccessibleDescription(/Failed \d\d:\d\d/);
  expect(trigger.querySelector("time")).toHaveAttribute(
    "datetime",
    run.started_at,
  );
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(trigger);
  expect(await screen.findByText(run.events[0].line)).toBeVisible();
  expect(trigger).toHaveAttribute("aria-expanded", "true");
  expect(container.querySelector("img[src=x]")).toBeNull();

  fireEvent.click(trigger);
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(
    fetch.mock.calls
      .filter(([url]) => typeof url === "string" && url.startsWith("/api/runs"))
      .map(([url, options]) => [url, options?.method ?? "GET"]),
  ).toEqual([
    ["/api/runs", "GET"],
    ["/api/runs/7", "GET"],
  ]);
});

it("recovers logs in place without leaking backend details", async () => {
  const notify = vi.spyOn(toast, "add");
  let fail = true;
  vi.stubGlobal("fetch", async (path: string) => {
    if (path === "/api/runs" && fail) {
      return Response.json(
        { detail: "RuntimeError: /var/tmp/local.sqlite" },
        { status: 502 },
      );
    }
    return Response.json([]);
  });

  mount();

  const retry = await screen.findByRole("button", { name: "Retry" });
  expect(retry).toBeVisible();
  expect(document.body).not.toHaveTextContent("local.sqlite");
  expect(notify).not.toHaveBeenCalled();

  fail = false;
  fireEvent.click(retry);
  expect(await screen.findByText("No logs yet.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
});

it("shows the selected run beside wide Logs and keeps raw errors in diagnostics", async () => {
  vi.mocked(useMobile).mockReturnValue(false);
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === "(min-width: 1440px)",
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  const error = "TerritoryRestricted: Recording unavailable here.";
  const runs = [
    { id: 21, kind: "sync", status: "done" },
    {
      id: 20,
      kind: "sync",
      status: "failed",
      error,
      progress: {
        stages: [
          {
            id: "enrichment",
            status: "done",
            warning: "1 lookups failed. 2 deferred.",
          },
        ],
      },
    },
  ];
  const fetch = vi.fn<typeof window.fetch>(async (path) =>
    Response.json(
      path === "/api/runs"
        ? runs
        : (runs.find((run) => path === "/api/runs/" + run.id) ?? []),
    ),
  );
  vi.stubGlobal("fetch", fetch);
  const { container } = mount();
  await screen.findByText(/#21 · sync/);
  expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/runs/20");
  const buttons = screen.getAllByRole("button", { name: /Details for/ });
  expect(buttons[0]).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("Recording unavailable here.")).toBeVisible();
  fireEvent.click(buttons[1]);
  await screen.findByText(/#20 · sync/);
  expect(buttons[1]).toHaveAttribute("aria-pressed", "true");
  expect(container.querySelector(".activity-details")).toHaveTextContent(
    "1 lookup failed. 2 deferred.",
  );
  expect(container.querySelector(".activity-row .saved-progress")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Error" }));
  expect(screen.getByText(error)).toBeVisible();
});

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { queryClient } from "@/lib/api";
import { Activity } from "./activity";
import { RunsProvider } from "./runs";

vi.mock("@/hooks/use-mobile", () => ({ useMobile: () => true }));

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.unstubAllGlobals();
});

it("opens expired diagnostics on demand without repeating a login", async () => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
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
  const { container } = render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <RunsProvider onComplete={vi.fn()}>
          <Activity onConnections={onConnections} />
        </RunsProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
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

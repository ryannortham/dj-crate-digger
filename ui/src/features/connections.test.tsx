import { QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { toast } from "@/components/ui/toast";
import { clearDrafts } from "@/lib/autosave";
import { queryClient } from "@/lib/api";
import { Connections } from "./connections";

vi.mock("./runs", () => ({
  useRuns: () => ({
    isConnectionBusy: () => false,
    connectionPhase: () => null,
  }),
}));
vi.mock("./collection-hosts", () => ({ CollectionHosts: () => null }));
vi.mock("@/components/setup", () => ({ SetupChecklist: () => null }));
vi.mock("@/components/ui/toast", () => ({
  toast: { add: vi.fn(), close: vi.fn() },
}));

afterEach(() => {
  cleanup();
  clearDrafts();
  queryClient.clear();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

function show(
  respond: (path: string, options: RequestInit) => Promise<Response>,
) {
  const enabled = {
    key: "enabled",
    type: "boolean",
    value: true,
    label: "Use this connection",
  };
  const folder = {
    key: "db_dir",
    label: "Database folder",
    directory: true,
    value: "/initial",
    type: "text",
  };
  const rows = [
    {
      kind: "collection",
      name: "rekordbox",
      label: "rekordbox",
      fields: [enabled, folder],
    },
    {
      kind: "provider",
      name: "tidal",
      label: "Tidal",
      fields: [{ ...enabled, value: false }],
      enabled: false,
      capabilities: ["login"],
    },
    {
      kind: "downloader",
      name: "streamrip",
      label: "Streamrip",
      fields: [{ ...enabled, key: "acquisition.enabled" }],
    },
    {
      kind: "importer",
      name: "beets",
      label: "Beets",
      fields: [{ ...folder, key: "library", label: "Download location" }],
    },
  ].map((row) => ({ capabilities: [], hints: [], enabled: true, ...row }));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, options: RequestInit) => {
      if (path === "/api/integrations") return Response.json(rows);
      if (path === "/api/settings") return Response.json({});
      return respond(path, options);
    }),
  );
  render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <Connections />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return rows;
}

it.each([200, 500])(
  "redacts failed collection checks (HTTP %i)",
  async (status) => {
    const message = "No readable rekordbox database in /missing";
    show(async () =>
      Response.json(
        status === 500 ? { detail: message } : { status: "failed", message },
        { status },
      ),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Test rekordbox connection" }),
    );
    await waitFor(() =>
      expect(toast.add).toHaveBeenCalledWith(
        expect.objectContaining({
          type: "error",
          description: "Couldn’t connect to rekordbox. Check its settings.",
        }),
      ),
    );
    expect(toast.add).toHaveBeenCalledTimes(1);
    expect(document.querySelector(".connection-result")).toBeNull();
    expect(document.body).not.toHaveTextContent(/Test passed|missing/);
  },
);

it.each([
  ["streamrip", "Streamrip runtime unavailable."],
  ["beets", "Download location is not writable."],
])(
  "reports a failed %s check even when the other check passes",
  async (name, message) => {
    const calls: string[] = [];
    show(async (path) => {
      calls.push(path);
      return Response.json(
        path.includes(name)
          ? { status: "failed", message }
          : { status: "done", message: "Ready." },
      );
    });
    const button = await screen.findByRole("button", {
      name: "Test Downloads connection",
    });
    fireEvent.click(button);
    await waitFor(() =>
      expect(button).toHaveAttribute("data-test-status", "failed"),
    );
    expect(calls.sort()).toEqual([
      "/api/integrations/downloader/streamrip/check",
      "/api/integrations/importer/beets/check",
    ]);
    expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].type).toBe("error");
    expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].description).toContain(
      message.slice(0, -1),
    );
  },
);

it("enables sign-in as soon as a provider is enabled", async () => {
  const writes: unknown[] = [];
  const rows = show(async (path, options) => {
    writes.push([path, JSON.parse(options.body as string)]);
    return Response.json({
      ...rows[1],
      enabled: true,
      fields: [{ ...rows[1].fields[0], value: true }],
    });
  });
  const login = await screen.findByRole("button", { name: "Sign in to Tidal" });
  expect(login).toBeDisabled();
  fireEvent.click(screen.getByLabelText("Enable Tidal"));
  await waitFor(() => expect(login).toBeEnabled());
  expect(login).toBeVisible();
  expect(writes).toEqual([
    ["/api/integrations/provider/tidal", { field: "enabled", value: true }],
  ]);
});

it("preserves a second folder edit while the first write is in flight", async () => {
  let finish!: () => void;
  const first = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const writes: string[] = [];
  const rows = show(async (_path, options) => {
    const { value } = JSON.parse(options.body as string) as { value: string };
    writes.push(value);
    if (writes.length === 1) await first;
    return Response.json({
      ...rows[0],
      fields: [rows[0].fields[0], { ...rows[0].fields[1], value }],
    });
  });
  const field = await screen.findByLabelText("Database folder");
  fireEvent.change(field, { target: { value: "/first" } });
  fireEvent.blur(field);
  await waitFor(() => expect(writes).toEqual(["/first"]));
  fireEvent.change(field, { target: { value: "/second" } });
  await act(async () => finish());
  await waitFor(() => expect(writes).toEqual(["/first", "/second"]));
  expect(field).toHaveValue("/second");
});

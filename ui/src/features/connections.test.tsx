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
import { afterEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { toast } from "@/components/ui/toast";
import { clearDrafts } from "@/lib/autosave";
import { queryClient } from "@/lib/api";
import { SetupPrompt } from "@/components/setup";
import { mobileQuery } from "@/hooks/use-mobile";
import { Connections } from "./connections";

const start = vi.hoisted(() => vi.fn());
vi.mock("./runs", () => ({
  useRuns: () => ({
    start,
    isConnectionBusy: () => false,
    connectionPhase: () => null,
  }),
}));
vi.mock("./collection-hosts", () => ({ CollectionHosts: () => null }));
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
  integrations?: unknown[],
  settings: Record<string, unknown> = {},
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
  ].map((row) => ({ capabilities: [], hints: [], enabled: true, ...row }));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, options: RequestInit) => {
      if (path === "/api/auth/state")
        return Response.json({ authenticated: true, username: "owner" });
      if (path === "/api/status")
        return Response.json({ setup: { needed: false, steps: [] } });
      if (path === "/api/integrations")
        return Response.json(integrations ?? rows);
      if (path === "/api/settings" && options?.method !== "PATCH")
        return Response.json(settings);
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
      await screen.findByLabelText("Test rekordbox connection", {
        selector: "button",
      }),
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

function downloadConnections() {
  return [
    {
      kind: "downloader",
      name: "streamrip",
      label: "Streamrip",
      fields: [
        {
          key: "acquisition.enabled",
          type: "boolean",
          value: true,
          label: "Use this connection",
        },
        {
          key: "quality",
          type: "choice",
          value: 1,
          label: "Streamrip quality",
          options: [
            [0, "256kbps AAC"],
            [1, "320kbps AAC"],
            [2, "16/44.1 FLAC"],
            [3, "24/44.1 FLAC"],
          ],
        },
      ],
    },
    {
      kind: "importer",
      name: "beets",
      label: "Beets",
      fields: [
        {
          key: "library",
          label: "Download location",
          directory: true,
          value: "/initial",
          type: "text",
        },
      ],
    },
  ].map((row) => ({ capabilities: [], hints: [], enabled: true, ...row }));
}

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
    }, downloadConnections());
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
  const heading = screen.getByRole("heading", { name: "Tidal" });
  expect(heading).toHaveAccessibleDescription("Off");
  heading.scrollIntoView = vi.fn();
  fireEvent.click(screen.getByRole("button", { name: "Go to Tidal" }));
  expect(heading).toHaveFocus();
  expect(heading.scrollIntoView).toHaveBeenCalled();
  fireEvent.click(screen.getByLabelText("Enable Tidal"));
  await waitFor(() => expect(login).toBeEnabled());
  expect(login).toBeVisible();
  expect(heading).toHaveAccessibleDescription("Enabled");
  expect(writes).toEqual([
    ["/api/integrations/provider/tidal", { field: "enabled", value: true }],
  ]);
});

it("keeps connection drafts mounted and remembers the phone disclosure across resizes", async () => {
  const media = Object.assign(new EventTarget(), { matches: true });
  vi.stubGlobal("matchMedia", (query: string) =>
    query === mobileQuery
      ? media
      : Object.assign(new EventTarget(), { matches: false }),
  );
  const resize = (compact: boolean) =>
    act(() => {
      media.matches = compact;
      media.dispatchEvent(new Event("change"));
    });
  show(async () => Response.json({}));
  const name = "rekordbox settings";
  const trigger = await screen.findByRole("button", { name });
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(trigger).toHaveAttribute("type", "button");
  expect(trigger).toHaveTextContent("Enabled");
  fireEvent.click(trigger);
  const field = screen.getByLabelText("Database folder");
  expect(
    document.getElementById(trigger.getAttribute("aria-controls")!),
  ).toContainElement(field);
  fireEvent.change(field, { target: { value: "/draft" } });
  fireEvent.click(trigger);
  expect(field).not.toBeVisible();
  resize(false);
  expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  expect(field).toBeVisible();
  resize(true);
  expect(field).not.toBeVisible();
  fireEvent.click(screen.getByRole("button", { name }));
  expect(field).toBeVisible();
  expect(field).toHaveValue("/draft");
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

const judge = {
  kind: "judge",
  name: "openai_decisions",
  label: "OpenAI Decisions",
  enabled: true,
  fields: [
    {
      key: "api_key",
      label: "API key",
      type: "password",
      value: "",
      configured: true,
    },
    { key: "model", label: "Assessment model", type: "text", value: "fixture" },
  ],
};

it("explains how to recover when the API predates connection fields", async () => {
  show(vi.fn(), [{ ...judge, fields: undefined }]);
  await waitFor(() => expect(toast.add).toHaveBeenCalled());
  const notification = vi.mocked(toast.add).mock.calls[0][0];
  expect(notification.type).toBe("error");
  expect(notification.description).toContain(
    "Connection settings are unavailable",
  );
  expect(notification.description).toContain("Restart the Crate Digger server");
});

it("retains a rejected secret only in its input and clears it after retry", async () => {
  vi.mocked(toast.add).mockReturnValue("key-failure");
  const writes: unknown[] = [];
  show(
    async (path, options) => {
      writes.push([path, JSON.parse(options.body as string)]);
      if (writes.length === 1)
        return Response.json(
          { detail: "Could not save the secret. Check permissions." },
          { status: 422 },
        );
      return Response.json(judge);
    },
    [judge],
  );
  const key = await screen.findByLabelText("API key");
  expect(key).toHaveValue("");
  expect(key).toHaveAttribute("placeholder", "••••••••");
  expect(key).toHaveAttribute("type", "password");
  const secret = "fixture-private-key";
  fireEvent.change(key, { target: { value: secret } });
  fireEvent.blur(key);
  await waitFor(() => expect(toast.add).toHaveBeenCalledOnce());
  expect(key).toHaveValue(secret);
  const notification = vi.mocked(toast.add).mock.calls[0][0];
  expect(notification.type).toBe("error");
  expect(notification.description).not.toContain(secret);
  expect(notification.actionProps).toMatchObject({
    "aria-label": "Retry API key for OpenAI Decisions",
  });
  act(() => {
    notification.actionProps!.onClick!(new MouseEvent("click") as never);
  });
  await waitFor(() => expect(key).toHaveValue(""));
  expect(toast.close).toHaveBeenCalledWith("key-failure");
  expect(document.body).not.toHaveTextContent(secret);
  const write = [
    "/api/integrations/judge/openai_decisions",
    { field: "api_key", value: secret },
  ];
  expect(writes).toEqual([write, write]);
});

it.each([false, true])(
  "checks Beatport capabilities after login (already connected %s)",
  async (connected) => {
    const row = {
      kind: "provider",
      name: "beatport",
      label: "Beatport",
      enabled: true,
      capabilities: ["login"],
      fields: [],
      connection: { connected },
    };
    const check = vi.fn(async () =>
      Response.json({
        status: "failed",
        message: "Beatport has not granted application catalogue access.",
      }),
    );
    start.mockImplementation(async () => {
      row.connection.connected = true;
      await queryClient.invalidateQueries({ queryKey: ["integrations"] });
    });
    show(check, [row]);
    fireEvent.click(
      await screen.findByRole("button", {
        name: connected ? "Reconnect Beatport" : "Sign in to Beatport",
      }),
    );
    await waitFor(() => expect(start).toHaveBeenCalledOnce());
    expect(start).toHaveBeenCalledWith(
      "integrations-login",
      { name: "beatport" },
      {
        name: "beatport",
        label: "Beatport",
        kind: "provider",
        popup: undefined,
      },
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Reconnect Beatport" }),
      ).toBeEnabled(),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Test Beatport connection" }),
    );
    await waitFor(() => expect(toast.add).toHaveBeenCalledOnce());
    expect(check).toHaveBeenCalledWith(
      "/api/integrations/provider/beatport/check",
      expect.objectContaining({ method: "POST" }),
    );
    const notification = vi.mocked(toast.add).mock.calls[0][0];
    expect(notification.type).toBe("error");
    expect(notification.title).toBeUndefined();
    expect(notification.description).toBe(
      "Couldn’t connect to Beatport. Check its settings.",
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText("Test passed")).toBeNull();
  },
);

it("saves the current folder before a check and invalidates success on edit", async () => {
  const calls: unknown[] = [];
  let finish!: (response: Response) => void;
  const checking = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const rows = show(async (path, options) => {
    if (path.endsWith("/check")) {
      calls.push(path);
      return checking;
    }
    const body = JSON.parse(options.body as string) as { value: string };
    calls.push(body);
    rows[0].fields[1].value = body.value;
    return Response.json(rows[0]);
  });
  const folder = await screen.findByLabelText("Database folder");
  const button = screen.getByRole("button", {
    name: "Test rekordbox connection",
  });
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  expect(document.querySelector(".connection-badge")).toBeNull();
  fireEvent.change(folder, { target: { value: "/latest" } });
  fireEvent.click(button);
  await waitFor(() =>
    expect(calls).toEqual([
      { field: "db_dir", value: "/latest" },
      "/api/integrations/collection/rekordbox/check",
    ]),
  );
  expect(button).toBeDisabled();
  expect(button).toHaveAttribute("data-test-status", "testing");
  await act(async () =>
    finish(Response.json({ status: "done", message: "Database readable." })),
  );
  await waitFor(() =>
    expect(button).toHaveAttribute("data-test-status", "done"),
  );
  expect(button).toBeEnabled();
  expect(toast.add).toHaveBeenCalledWith(
    expect.objectContaining({
      type: "success",
      description: "rekordbox connected.",
    }),
  );
  fireEvent.change(folder, { target: { value: "/changed" } });
  expect(button).toHaveAttribute("data-test-status", "idle");
});

it("flushes a folder draft when leaving Connections", async () => {
  const writes: unknown[] = [];
  const rows = show(async (_path, options) => {
    writes.push(JSON.parse(options.body as string));
    return Response.json(rows[0]);
  });
  const field = await screen.findByLabelText("Database folder");
  fireEvent.change(field, { target: { value: "/before-navigation" } });
  cleanup();
  await waitFor(() =>
    expect(writes).toEqual([{ field: "db_dir", value: "/before-navigation" }]),
  );
});

it.each([
  ["tidal", "Tidal"],
  ["soundcloud", "SoundCloud"],
  ["beatport", "Beatport"],
])(
  "explains rejected %s credentials and confirms a successful retry",
  async (name, label) => {
    const row = {
      kind: "provider",
      name,
      label,
      enabled: true,
      capabilities: ["login"],
      fields: [],
      connection: {
        connected: true,
        features: [{ label: "Catalogue", status: "verified" }],
      },
    };
    const check = vi
      .fn<(path: string) => Promise<Response>>()
      .mockResolvedValueOnce(
        Response.json({
          status: "failed",
          message: "Connection was rejected.",
        }),
      )
      .mockResolvedValueOnce(
        Response.json({
          status: "done",
          message: "Catalogue and previews verified.",
        }),
      );
    show(check, [row]);
    const reconnect = await screen.findByRole("button", {
      name: "Reconnect " + label,
    });
    expect(reconnect).toHaveTextContent("Reconnect");
    const button = screen.getByRole("button", {
      name: "Test " + label + " connection",
    });
    expect(button.parentElement).toContainElement(reconnect);
    fireEvent.click(button);
    await waitFor(() =>
      expect(button).toHaveAttribute("data-test-status", "failed"),
    );
    expect(toast.add).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "error",
        description: "Sign in to " + label + " again.",
      }),
    );
    fireEvent.click(button);
    await waitFor(() =>
      expect(button).toHaveAttribute("data-test-status", "done"),
    );
    expect(toast.add).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "success",
        description: label + " connected.",
      }),
    );
    expect(check.mock.calls.map(([path]) => path)).toEqual([
      "/api/integrations/provider/" + name + "/check",
      "/api/integrations/provider/" + name + "/check",
    ]);
    expect(document.body).not.toHaveTextContent(
      /Connection was rejected|Catalogue and previews verified/,
    );
  },
);

it("disables the judge check until assessment is enabled again", async () => {
  const settings = { judge_enabled: true };
  const writes: unknown[] = [];
  show(
    async (path, options) => {
      const body = JSON.parse(options.body as string) as typeof settings;
      writes.push([path, body]);
      Object.assign(settings, body);
      return Response.json(settings);
    },
    [judge],
    settings,
  );
  const toggle = await screen.findByRole("switch", {
    name: "Enable OpenAI Decisions",
  });
  const check = screen.getByRole("button", {
    name: "Test OpenAI Decisions connection",
  });
  expect(toggle).toBeChecked();
  fireEvent.click(toggle);
  await waitFor(() => expect(check).toBeDisabled());
  expect(toggle).not.toBeChecked();
  await waitFor(() => expect(writes).toHaveLength(1));
  fireEvent.click(toggle);
  await waitFor(() => expect(check).toBeEnabled());
  await waitFor(() =>
    expect(writes).toEqual([
      ["/api/settings", { judge_enabled: false }],
      ["/api/settings", { judge_enabled: true }],
    ]),
  );
});

it("renders non-judge connection forms immediately while settings are still pending", async () => {
  let resolveSettings!: (response: Response) => void;
  const rows = [
    {
      kind: "collection",
      name: "rekordbox",
      label: "rekordbox",
      enabled: true,
      capabilities: [],
      hints: [],
      fields: [
        {
          key: "enabled",
          type: "boolean",
          value: true,
          label: "Use this connection",
        },
        {
          key: "db_dir",
          label: "Database folder",
          directory: true,
          value: "/initial",
          type: "text",
        },
      ],
    },
    {
      ...judge,
      capabilities: [],
      hints: [],
    },
    {
      kind: "provider",
      name: "tidal",
      label: "Tidal",
      enabled: false,
      capabilities: ["login"],
      hints: [],
      fields: [
        {
          key: "enabled",
          type: "boolean",
          value: false,
          label: "Use this connection",
        },
      ],
    },
  ];
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      if (path === "/api/auth/state")
        return Promise.resolve(
          Response.json({ authenticated: true, username: "owner" }),
        );
      if (path === "/api/status")
        return Promise.resolve(
          Response.json({ setup: { needed: false, steps: [] } }),
        );
      if (path === "/api/integrations")
        return Promise.resolve(Response.json(rows));
      if (path === "/api/settings")
        return new Promise<Response>((resolve) => {
          resolveSettings = resolve;
        });
      throw new Error(`Unexpected fetch: ${path}`);
    }),
  );

  render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <Connections />
      </TooltipProvider>
    </QueryClientProvider>,
  );

  expect(await screen.findByLabelText("Database folder")).toHaveValue(
    "/initial",
  );
  expect(
    screen.getByRole("button", { name: "Sign in to Tidal" }),
  ).toBeVisible();
  expect(
    screen.queryByRole("switch", { name: "Enable OpenAI Decisions" }),
  ).toBeNull();
  expect(
    screen.getByRole("status", { name: "Loading OpenAI Decisions settings…" }),
  ).toBeInTheDocument();

  await act(async () =>
    resolveSettings(Response.json({ judge_enabled: false })),
  );

  const toggle = await screen.findByRole("switch", {
    name: "Enable OpenAI Decisions",
  });
  expect(toggle).not.toBeChecked();
  expect(
    screen.getByRole("button", { name: "Test OpenAI Decisions connection" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("status", {
      name: "Loading OpenAI Decisions settings…",
    }),
  ).toBeNull();
});

it("opens setup and updates the checklist as connections become ready", async () => {
  const onConnections = vi.fn();
  const prompt = render(
    <SetupPrompt onConnections={onConnections} onSkip={vi.fn()} />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Open Connections" }));
  expect(onConnections).toHaveBeenCalledOnce();
  prompt.unmount();

  const step = {
    kind: judge.kind,
    name: judge.name,
    label: judge.label,
    configured: false,
  };
  const setSetup = (needed: boolean, configured: boolean) =>
    queryClient.setQueryData(["status"], {
      setup: { needed, steps: [{ ...step, configured }] },
    });
  setSetup(true, false);
  show(vi.fn(), [judge]);
  const checklist = await screen.findByRole("region", {
    name: "Getting started",
  });
  expect(checklist).toHaveTextContent("Needs setup");
  expect(await screen.findByLabelText("API key")).toBeEnabled();
  setSetup(true, true);
  await waitFor(() => expect(checklist).toHaveTextContent("Configured"));
  setSetup(false, true);
  await waitFor(() => expect(checklist).not.toBeInTheDocument());
  expect(start).not.toHaveBeenCalled();
});

it("saves download settings and updates the navigation cache after each toggle", async () => {
  const writes: unknown[] = [];
  const rows = downloadConnections();
  show(async (path, options) => {
    const update = JSON.parse(options.body as string) as {
      field: string;
      value: boolean | number;
    };
    writes.push([path, options.method, update.field, update.value]);
    const downloader = rows.find((row) => row.kind === "downloader")!;
    const field = downloader.fields.find((item) => item.key === update.field)!;
    field.value = update.value;
    return Response.json(downloader);
  }, rows);
  const toggle = await screen.findByLabelText("Enable Downloads");
  const card = within(toggle.closest("fieldset")!);
  expect(toggle).toBeChecked();
  expect(card.getAllByRole("switch")).toHaveLength(1);
  expect(screen.queryByRole("heading", { name: /Streamrip|Beets/ })).toBeNull();
  expect(
    card.queryByRole("button", {
      name: /Sign in to Streamrip|Reconnect Streamrip/,
    }),
  ).toBeNull();
  expect(
    card.queryByLabelText(
      /Saved Streamrip configuration|Beets configuration|Beets database/,
    ),
  ).toBeNull();
  expect(
    card.queryByText(
      /Available quality depends|Where completed downloads are saved/,
    ),
  ).toBeNull();
  expect(card.getByLabelText("Download location")).toHaveValue("/initial");
  expect(
    card.getByRole("button", { name: "Browse download location" }),
  ).toBeVisible();
  const quality = within(
    card.getByRole("radiogroup", { name: "Streamrip quality" }),
  );
  expect(
    quality.getAllByRole("radio").map((option) => option.textContent),
  ).toEqual(["256kbps AAC", "320kbps AAC", "16/44.1 FLAC", "24/44.1 FLAC"]);
  expect(quality.getByRole("radio", { name: "320kbps AAC" })).toBeChecked();
  fireEvent.click(quality.getByRole("radio", { name: "16/44.1 FLAC" }));
  await waitFor(() => expect(writes).toHaveLength(1));
  for (const enabled of [false, true]) {
    fireEvent.click(toggle);
    await waitFor(() =>
      expect(queryClient.getQueryData(["downloads-enabled"])).toBe(enabled),
    );
    expect(toggle).toHaveAttribute("aria-checked", String(enabled));
  }
  const path = "/api/integrations/downloader/streamrip";
  expect(writes).toEqual([
    [path, "PATCH", "quality", 2],
    [path, "PATCH", "acquisition.enabled", false],
    [path, "PATCH", "acquisition.enabled", true],
  ]);
});

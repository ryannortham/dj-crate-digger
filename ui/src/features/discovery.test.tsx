import { QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { queryClient } from "@/lib/api";
import { clearDrafts } from "@/lib/autosave";
import { toast } from "@/components/ui/toast";
import { Discovery } from "./discovery";

const initial = {
  intent_weight: 1.7,
  freshness_weight: 0.37,
  freshness_half_life_days: 137,
  search_target_exploration_share: 0.13333333333333333,
  popularity_preference: 0,
  notes: "Rolling tracks",
};
const writes: { body: unknown; respond: (response: Response) => void }[] = [];
let settings: typeof initial;
beforeEach(() => {
  settings = { ...initial };
  writes.length = 0;
  vi.spyOn(toast, "add").mockReturnValue("failure");
  vi.spyOn(toast, "close").mockImplementation(() => {});
  vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
    if (url === "/api/integrations") return Promise.resolve(new Response("[]"));
    expect(url).toBe("/api/settings");
    if (init.method !== "PATCH")
      return Promise.resolve(new Response(JSON.stringify(settings)));
    return new Promise<Response>((respond) =>
      writes.push({ body: JSON.parse(init.body as string), respond }),
    );
  });
});
afterEach(() => {
  cleanup();
  clearDrafts();
  queryClient.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function mount() {
  const view = render(
    <QueryClientProvider client={queryClient}>
      <Discovery />
    </QueryClientProvider>,
  );
  await screen.findByText("Prefer", { selector: "button" });
  return view;
}
const choice = (name: string) => screen.getByText(name, { selector: "button" });
async function respond(index: number, error?: string) {
  await waitFor(() => expect(writes).toHaveLength(index + 1));
  const { body, respond } = writes[index];
  if (!error) Object.assign(settings, body);
  await act(async () =>
    respond(
      new Response(JSON.stringify(error ? { detail: error } : settings), {
        status: error ? 422 : 200,
      }),
    ),
  );
}

it("preserves custom values on visits and only patches the corrected exploration choice", async () => {
  const view = await mount();
  expect(
    screen.queryByRole("heading", { name: "Discovery" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("heading", { name: "Explore", level: 2 }),
  ).toBeVisible();
  expect(
    screen.getByRole("heading", { name: "Popularity", level: 2 }),
  ).toBeVisible();
  expect(screen.getAllByRole("radiogroup")).toHaveLength(2);
  expect(screen.queryByRole("slider")).toBeNull();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByText("Rolling tracks")).toBeNull();
  expect(screen.queryByLabelText("Fade over")).toBeNull();
  expect(screen.queryByRole("radiogroup", { name: "Track age" })).toBeNull();
  expect(choice("10%")).toBeChecked();
  view.unmount();
  const remounted = await mount();
  expect(writes).toHaveLength(0);
  fireEvent.click(choice("40%"));
  await respond(0, "Choose a larger value");
  expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].type).toBe("error");
  expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].description).toContain(
    "Choose a larger value",
  );
  expect(choice("40%")).toBeChecked();
  fireEvent.click(choice("30%"));
  await respond(1);
  expect(writes.map((w) => w.body)).toEqual([
    { search_target_exploration_share: 0.4 },
    { search_target_exploration_share: 0.3 },
  ]);
  expect(settings).toEqual({
    ...initial,
    search_target_exploration_share: 0.3,
  });
  remounted.unmount();
  clearDrafts();
  queryClient.clear();
  await mount();
  expect(choice("30%")).toBeChecked();
});

it("keeps a rejected popularity choice and retries it after navigating away", async () => {
  const view = await mount();
  fireEvent.click(choice("Prefer"));
  await respond(0, "Please try another preference");
  expect(choice("Prefer")).toBeChecked();
  expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].type).toBe("error");
  expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].description).toContain(
    "Please try another preference",
  );
  view.unmount();
  // Leaving the field and fetching settings on remount both flush pending drafts.
  await respond(1, "Please try another preference");
  const returning = await mount();
  expect(choice("Prefer")).toBeChecked();
  await respond(2, "Please try another preference");
  const retry = vi.mocked(toast.add).mock.calls.at(-1)![0].actionProps!;
  expect(retry.children).toBe("Retry");
  act(() => {
    retry.onClick!(new MouseEvent("click") as never);
  });
  await respond(3);
  expect(settings).toEqual({ ...initial, popularity_preference: 0.5 });
  expect(choice("Prefer").closest("[data-setting]")).toHaveAttribute(
    "aria-busy",
    "false",
  );
  expect(toast.close).toHaveBeenCalledWith("failure");
  returning.unmount();
});

it("flushes an edit made in flight even if the field unmounts", async () => {
  const view = await mount();
  fireEvent.click(choice("Prefer"));
  expect(choice("Prefer").closest("[data-setting]")).toHaveAttribute(
    "aria-busy",
    "true",
  );
  fireEvent.click(choice("Strongly prefer"));
  view.unmount();
  await respond(0);
  await respond(1);
  expect(writes.map((w) => w.body)).toEqual([
    { popularity_preference: 0.5 },
    { popularity_preference: 1 },
  ]);
  expect(settings).toEqual({ ...initial, popularity_preference: 1 });
  await mount();
  expect(choice("Strongly prefer")).toBeChecked();
});

it("renders settings controls immediately while integrations are still pending", async () => {
  let resolveIntegrations!: (response: Response) => void;
  vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
    if (url === "/api/integrations")
      return new Promise<Response>((resolve) => {
        resolveIntegrations = resolve;
      });
    expect(url).toBe("/api/settings");
    expect(init.method).not.toBe("PATCH");
    return Promise.resolve(new Response(JSON.stringify(settings)));
  });

  render(
    <QueryClientProvider client={queryClient}>
      <Discovery />
    </QueryClientProvider>,
  );

  expect(
    await screen.findByText("Prefer", { selector: "button" }),
  ).toBeVisible();
  expect(
    screen.getByRole("heading", { name: "Explore", level: 2 }),
  ).toBeVisible();
  expect(
    screen.getByRole("heading", { name: "Popularity", level: 2 }),
  ).toBeVisible();
  expect(
    screen.getByRole("status", { name: "Loading source settings…" }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("heading", { name: "Sets per artist", level: 2 }),
  ).toBeNull();

  await act(async () =>
    resolveIntegrations(
      Response.json([
        {
          kind: "source",
          name: "1001tracklists",
          label: "1001Tracklists",
          enabled: true,
          capabilities: [],
          hints: [],
          fields: [
            {
              key: "max_tracklists_per_search",
              label: "Sets per artist",
              type: "integer",
              value: 3,
            },
          ],
        },
      ]),
    ),
  );

  expect(
    await screen.findByRole("heading", { name: "Sets per artist", level: 2 }),
  ).toBeVisible();
  expect(choice("3")).toBeChecked();
  expect(
    screen.queryByRole("status", { name: "Loading source settings…" }),
  ).toBeNull();
});

it("keeps settings controls visible when integrations fail to load", async () => {
  vi.stubGlobal("fetch", (url: string) => {
    if (url === "/api/integrations")
      return Promise.resolve(
        Response.json({ detail: "Sources unavailable" }, { status: 500 }),
      );
    return Promise.resolve(new Response(JSON.stringify(settings)));
  });

  render(
    <QueryClientProvider client={queryClient}>
      <Discovery />
    </QueryClientProvider>,
  );

  expect(
    await screen.findByText("Prefer", { selector: "button" }),
  ).toBeVisible();
  await waitFor(() =>
    expect(toast.add).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "error",
        actionProps: expect.objectContaining({ children: "Reload" }) as unknown,
      }),
    ),
  );
  expect(
    screen.getByRole("heading", { name: "Explore", level: 2 }),
  ).toBeVisible();
});

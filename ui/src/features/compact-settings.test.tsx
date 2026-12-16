import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useMobile } from "@/hooks/use-mobile";
import { GroupingSection } from "@/components/grouping-section";
import { SettingsDisclosure } from "@/components/settings-disclosure";
import { Security } from "./security";
import { McpKey } from "./mcp-key";

vi.mock("@/hooks/use-mobile", () => ({ useMobile: vi.fn(() => true) }));

afterEach(() => {
  cleanup();
  vi.mocked(useMobile).mockReset();
  vi.unstubAllGlobals();
});

it("keeps edits mounted when a settings panel closes", () => {
  render(
    <SettingsDisclosure title="Set up a computer">
      <input aria-label="Computer name" />
    </SettingsDisclosure>,
  );
  const summary = screen.getByText("Set up a computer").closest("summary")!;
  expect(summary).toHaveAttribute("data-mobile-trigger");
  expect(summary.closest('[data-mobile-panel="list"]')).toBeInTheDocument();
  fireEvent.click(summary);
  const name = screen.getByRole("textbox");
  fireEvent.change(name, { target: { value: "Studio" } });
  fireEvent.click(summary);
  expect(summary.parentElement).not.toHaveAttribute("open");
  fireEvent.click(summary);
  expect(screen.getByRole("textbox")).toHaveValue("Studio");
});

it("keeps the setup field and phone disclosure state across layout changes", () => {
  const setup = () => (
    <SettingsDisclosure title="Set up a computer">
      <input aria-label="Computer name" />
    </SettingsDisclosure>
  );
  const { rerender } = render(setup());
  const summary = screen.getByText("Set up a computer").closest("summary")!;
  const details = summary.parentElement!;
  fireEvent.click(summary);
  fireEvent(details, new Event("toggle"));
  const field = screen.getByRole("textbox");
  fireEvent.change(field, { target: { value: "Studio" } });
  field.focus();
  vi.mocked(useMobile).mockReturnValue(false);
  rerender(setup());
  expect(summary).not.toBeVisible();
  expect(field).toHaveFocus();
  expect(field).toBeVisible();
  vi.mocked(useMobile).mockReturnValue(true);
  rerender(setup());
  expect(summary).toBeVisible();
  expect(field).toBeVisible();
  expect(field).toHaveValue("Studio");
  fireEvent.click(summary);
  fireEvent(details, new Event("toggle"));
  vi.mocked(useMobile).mockReturnValue(false);
  rerender(setup());
  expect(field).toBeVisible();
  vi.mocked(useMobile).mockReturnValue(true);
  rerender(setup());
  expect(field).not.toBeVisible();
});

it("keeps grouping hints separate from the action name in a shared row", () => {
  render(
    <GroupingSection
      id="artists"
      title="Merge artists"
      help="Link other names to one artist."
    >
      <p>Other names</p>
    </GroupingSection>,
  );
  const action = screen.getByRole("button", { name: "Merge artists" });
  expect(
    screen.getByRole("region", { name: "Merge artists" }),
  ).toContainElement(action);
  expect(action).toHaveAccessibleDescription("Link other names to one artist.");
  expect(action).toHaveAttribute("data-mobile-trigger");
  expect(action.closest('[data-mobile-panel="list"]')).toBeInTheDocument();
  fireEvent.click(action);
  expect(screen.getByText("Other names")).toBeVisible();
});

it("keeps all account actions in one list with one open task", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json({ username: "owner" })),
  );
  render(<Security />);
  const username = await screen.findByText("owner");
  const list = username.closest('[data-mobile-panel="list"]')!;
  expect(list.querySelectorAll("[data-mobile-trigger]")).toHaveLength(3);
  expect(screen.queryByText(/API key/i)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Change username" }));
  expect(screen.getByLabelText("New username")).toHaveValue("owner");
  fireEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(screen.queryByLabelText("New username")).not.toBeInTheDocument();
  expect(screen.getByLabelText("New password")).toHaveAttribute(
    "autocomplete",
    "new-password",
  );
});

it("copies the revealed MCP key and hides it when verification expires", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  const paths: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string) => {
      paths.push(path);
      return Response.json(
        path === "/api/auth/key/reveal" ? { key: "fixture-key" } : {},
      );
    }),
  );
  vi.useFakeTimers();
  try {
    await act(async () => {
      render(<McpKey />);
    });
    expect(paths).toEqual(["/api/auth/state"]);
    const password = screen.getByLabelText("Crate Digger password");
    fireEvent.change(password, { target: { value: "test-password" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Reveal API key" }));
    });
    expect(paths.slice(1)).toEqual([
      "/api/auth/verify",
      "/api/auth/key/reveal",
    ]);
    expect(screen.getByDisplayValue("fixture-key")).toBeVisible();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Copy API key" }));
    });
    expect(writeText).toHaveBeenCalledWith("fixture-key");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300_000);
    });
    expect(screen.queryByDisplayValue("fixture-key")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Crate Digger password")).toHaveValue("");
  } finally {
    vi.useRealTimers();
  }
});

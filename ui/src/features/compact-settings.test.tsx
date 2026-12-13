import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { GroupingSection } from "@/components/grouping-section";
import { SettingsDisclosure } from "./compact-settings";
import { Security } from "./security";

vi.mock("@/hooks/use-mobile", () => ({ useMobile: () => true }));

afterEach(() => {
  cleanup();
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
  expect(list.querySelectorAll("[data-mobile-trigger]")).toHaveLength(4);
  fireEvent.click(screen.getByRole("button", { name: "Change username" }));
  expect(screen.getByLabelText("New username")).toHaveValue("owner");
  fireEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(screen.queryByLabelText("New username")).not.toBeInTheDocument();
  expect(screen.getByLabelText("New password")).toHaveAttribute(
    "autocomplete",
    "new-password",
  );
});

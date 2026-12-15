import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ErrorBoundary } from "./error-boundary";
import { Toaster } from "./ui/toast";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
function Broken(): never {
  throw new Error("Render fixture failed");
}

it("shows branded recovery with collapsed real diagnostics and no duplicate toast", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  render(
    <>
      <Toaster />
      <ErrorBoundary>
        <Broken />
      </ErrorBoundary>
    </>,
  );
  const recovery = within(
    screen.getByRole("region", { name: "Error recovery" }),
  );
  expect(recovery.getByRole("link", { name: "Crate Digger" })).toHaveAttribute(
    "href",
    "?view=queue",
  );
  expect(recovery.getByRole("heading", { level: 1 })).toHaveTextContent(
    "Crate Digger",
  );
  expect(recovery.getByRole("button", { name: "Reload" })).toBeEnabled();
  const trigger = screen.getByRole("button", { name: "Technical details" });
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText(/Error: Render fixture failed/)).toBeNull();
  fireEvent.click(trigger);
  expect(trigger).toHaveAttribute("aria-expanded", "true");
  const details = document.getElementById(
    trigger.getAttribute("aria-controls")!,
  )!;
  expect(details).toHaveTextContent("Error: Render fixture failed");
  expect(details).toHaveTextContent("Component trace");
  fireEvent.click(trigger);
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(details).not.toBeVisible();
  expect(document.querySelector('[data-slot="toast"]')).toBeNull();
  expect(screen.queryByText(/reconnect/)).toBeNull();
});

it("contains the failure while preserving the shell and offers only reload", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  render(
    <>
      <input aria-label="Shell draft" defaultValue="Keep this" />
      <ErrorBoundary scope="this page">
        <Broken />
      </ErrorBoundary>
    </>,
  );
  expect(screen.getByRole("textbox")).toHaveValue("Keep this");
  expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong");
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  expect(
    screen.getAllByRole("button").map((button) => button.textContent),
  ).toEqual(["Reload", "Technical details"]);
  expect(screen.getByRole("button", { name: "Reload" })).toBeVisible();
  expect(screen.queryByText(/Try this section|unexpected error/)).toBeNull();
});

it("clears the failed section when navigation changes its reset key", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const { rerender } = render(
    <ErrorBoundary scope="this page" resetKey="genres">
      <Broken />
    </ErrorBoundary>,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong");
  rerender(
    <ErrorBoundary scope="this page" resetKey="queue">
      <p>Recommendations</p>
    </ErrorBoundary>,
  );
  expect(screen.getByText("Recommendations")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});

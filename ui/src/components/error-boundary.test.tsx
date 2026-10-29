import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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
  expect(screen.getByRole("link", { name: "Crate Digger" })).toHaveAttribute(
    "href",
    "?view=dig",
  );
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "Couldn’t open Crate Digger",
  );
  expect(screen.getByRole("button", { name: "Reload app" })).toBeVisible();
  const details = document.querySelector("details")!;
  expect(details.open).toBe(false);
  fireEvent.click(screen.getByText("Technical details"));
  expect(details.open).toBe(true);
  expect(details).toHaveTextContent("Error: Render fixture failed");
  expect(details).toHaveTextContent("Component trace");
  expect(document.querySelector('[data-slot="toast"]')).toBeNull();
  expect(screen.queryByText(/reconnect/)).toBeNull();
});

it("retries a failed section without remounting the surrounding shell", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  let broken = true;
  function Page() {
    return broken ? <Broken /> : <p>Recovered page</p>;
  }
  render(
    <>
      <input aria-label="Shell draft" defaultValue="Keep this" />
      <ErrorBoundary scope="this page">
        <Page />
      </ErrorBoundary>
    </>,
  );
  const draft = screen.getByRole("textbox");
  broken = false;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(screen.getByText("Recovered page")).toBeVisible();
  expect(screen.getByRole("textbox")).toBe(draft);
  expect(draft).toHaveValue("Keep this");
});

it("clears the failed section when navigation changes its reset key", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const { rerender } = render(
    <ErrorBoundary scope="this page" resetKey="genres">
      <Broken />
    </ErrorBoundary>,
  );
  expect(screen.getByRole("alert")).toHaveTextContent(
    "Couldn’t display this page",
  );
  rerender(
    <ErrorBoundary scope="this page" resetKey="queue">
      <p>Recommendations</p>
    </ErrorBoundary>,
  );
  expect(screen.getByText("Recommendations")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});

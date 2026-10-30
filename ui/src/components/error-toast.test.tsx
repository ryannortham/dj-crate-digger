import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Toaster, toast } from "./ui/toast";
import { Failure, SaveFeedback } from "./shared";
import { showErrorToast, useErrorToast } from "./error-toast";

afterEach(() => {
  cleanup();
  toast.close();
  vi.restoreAllMocks();
});

it("announces one error toast across rerenders, retries the latest action and clears on recovery", async () => {
  const report = vi.spyOn(console, "error").mockImplementation(() => {});
  const first = vi.fn(),
    latest = vi.fn();
  function Notification({
    error,
    retry,
  }: {
    error: string;
    retry: () => void;
  }) {
    useErrorToast(error, { title: "Couldn’t save", retry });
    return null;
  }
  const view = (error: string, retry = first) => (
    <>
      <Toaster />
      <Notification error={error} retry={retry} />
    </>
  );
  const { rerender } = render(view(""));
  const add = vi.spyOn(toast, "add");
  rerender(view("Please try again."));
  const notification = await screen.findByRole("alertdialog", { hidden: true });
  expect(notification).toHaveTextContent("Please try again.");
  rerender(view("Please try again.", latest));
  expect(add).toHaveBeenCalledOnce();
  fireEvent.click(notification.querySelector('[data-slot="toast-action"]')!);
  expect(latest).toHaveBeenCalledOnce();
  expect(first).not.toHaveBeenCalled();
  expect(report).not.toHaveBeenCalled();
  rerender(view(""));
  await waitFor(() =>
    expect(
      screen.queryByRole("alertdialog", { hidden: true }),
    ).not.toBeInTheDocument(),
  );
});

it("shows one load-error toast with recovery and no inline error panel", async () => {
  const retry = vi.fn();
  const { container } = render(
    <>
      <Toaster />
      <Failure error="Offline" retry={retry} />
    </>,
  );
  const notification = await screen.findByRole("alertdialog", { hidden: true });
  expect(notification).toHaveTextContent("Offline");
  expect(notification.querySelector('[data-slot="toast-title"]')).toBeNull();
  expect(container.querySelector('[data-slot="alert"]')).toBeNull();
  expect(notification.querySelector("pre")).toBeNull();
  expect(
    notification.querySelector('[data-slot="toast-description"]'),
  ).toHaveTextContent("Offline");
  expect(
    notification.querySelector('[data-slot="collapsible-trigger"]'),
  ).toBeNull();
  expect(notification.querySelector('[data-slot="toast-icon"]')).not.toBeNull();
  fireEvent.click(notification.querySelector('[data-slot="toast-action"]')!);
  expect(retry).toHaveBeenCalledOnce();
});

it("keeps a save error in a toast while preserving the draft and clears on recovery", async () => {
  const retry = vi.fn();
  const view = (error: string) => (
    <>
      <Toaster />
      <input aria-label="Draft" defaultValue="Keep this" />
      <SaveFeedback saving={false} error={error} retry={retry} />
    </>
  );
  const { rerender, container } = render(view("Offline"));
  const notification = await screen.findByRole("alertdialog", { hidden: true });
  expect(container.querySelector('[data-slot="alert"]')).toBeNull();
  expect(screen.getByRole("textbox")).toHaveValue("Keep this");
  fireEvent.click(notification.querySelector('[data-slot="toast-action"]')!);
  expect(retry).toHaveBeenCalledOnce();
  rerender(view(""));
  await waitFor(() =>
    expect(screen.queryByRole("alertdialog", { hidden: true })).toBeNull(),
  );
});

it("shows only the message with a flat recovery icon", async () => {
  render(<Toaster />);
  showErrorToast("Task failed", { title: "Task failed" });
  const notification = await screen.findByRole("alertdialog", { hidden: true });
  expect(
    notification.querySelector('[data-slot="toast-description"]'),
  ).toHaveTextContent("Task failed");
  expect(
    notification.querySelector('[data-slot="toast-action"]'),
  ).toHaveAttribute("aria-label", "Reload");
  expect(
    notification.querySelector('[data-slot="toast-action"]'),
  ).toHaveAttribute("data-variant", "ghost");
  const action = notification.querySelector('[data-slot="toast-action"]')!;
  expect(action.textContent).toBe("");
  expect(action.querySelector("svg")).not.toBeNull();
  expect(
    notification.querySelectorAll('[data-slot="toast-title"]'),
  ).toHaveLength(0);
});

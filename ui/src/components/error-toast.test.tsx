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
import { useErrorToast } from "./error-toast";

afterEach(() => {
  cleanup();
  toast.close();
  vi.restoreAllMocks();
});

it("announces one error toast across rerenders, retries the latest action and clears on recovery", async () => {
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
  expect(notification).toHaveTextContent("Couldn’t save");
  expect(notification).toHaveTextContent("Please try again.");
  rerender(view("Please try again.", latest));
  expect(add).toHaveBeenCalledOnce();
  fireEvent.click(notification.querySelector('[data-slot="toast-action"]')!);
  expect(latest).toHaveBeenCalledOnce();
  expect(first).not.toHaveBeenCalled();
  rerender(view(""));
  await waitFor(() =>
    expect(
      screen.queryByRole("alertdialog", { hidden: true }),
    ).not.toBeInTheDocument(),
  );
});

it("keeps load errors and their retry beside the content without a duplicate toast", () => {
  const retry = vi.fn();
  render(
    <>
      <Toaster />
      <Failure error="Offline" retry={retry} />
    </>,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("Offline");
  expect(document.querySelector('[data-slot="toast"]')).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(retry).toHaveBeenCalledOnce();
});

it("keeps save failures visible until recovery", () => {
  const retry = vi.fn();
  const { rerender } = render(
    <SaveFeedback saving={false} error="Offline" retry={retry} />,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("Couldn’t save");
  expect(screen.getByRole("alert")).toHaveTextContent("Offline");
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(retry).toHaveBeenCalledOnce();
  rerender(<SaveFeedback saving={false} error="" retry={retry} />);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

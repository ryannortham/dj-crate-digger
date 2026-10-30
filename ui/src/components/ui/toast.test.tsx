import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Toaster, createToastManager } from "./toast";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("fits the expanded sidebar and restores the default width when collapsed", async () => {
  let resized = () => {};
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  let width = 400;
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      return {
        width: this.id === "inspector" ? width : 0,
        height: 600,
        right: 1000,
        bottom: 700,
      } as DOMRect;
    },
  );
  render(
    <div id="root">
      <aside id="inspector" />
      <Toaster toastManager={createToastManager()} />
    </div>,
  );
  const viewport = document.querySelector<HTMLElement>(
    '[data-slot="toast-viewport"]',
  )!;
  expect(viewport.style.width).toContain("400px");
  width = 500;
  act(() => resized());
  await waitFor(() => expect(viewport.style.width).toContain("500px"));
  document.getElementById("inspector")!.classList.add("collapsed");
  await waitFor(() => expect(viewport.style.width).toBe(""));
});

it("renders reusable status toasts with working Undo actions and dismissal", async () => {
  const manager = createToastManager();
  const undo = vi.fn();
  render(<Toaster toastManager={manager} />);
  act(() => {
    manager.add({
      description: "Selector removed",
      type: "success",
      actionProps: { children: "Undo", onClick: undo },
    });
  });
  expect(await screen.findByText("Selector removed")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(undo).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "Close toast" }));
  await waitFor(() =>
    expect(screen.queryByText("Selector removed")).not.toBeInTheDocument(),
  );
});

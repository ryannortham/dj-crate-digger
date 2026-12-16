import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { ListLoading } from "./shared";
import { LoadingTransition } from "./loading-transition";

afterEach(cleanup);

it("keeps the existing tracks in place while the next page loads", () => {
  const list = (pending: boolean) => (
    <>
      <div className="track-row">First track</div>
      {pending && <ListLoading label="Loading more tracks" />}
    </>
  );
  const { container, rerender } = render(list(false));
  const row = screen.getByText("First track");
  rerender(list(true));
  const status = screen.getByRole("status", { name: "Loading more tracks" });
  expect(status).toHaveTextContent("Loading more tracks");
  expect(status.querySelector("svg")).toHaveClass("motion-safe:animate-spin");
  expect(container.querySelectorAll(".track-row")).toHaveLength(1);
  expect(row.nextElementSibling).toBe(status);
  expect(container.querySelector('[data-slot="skeleton"]')).toBeNull();
});

it("replaces the list indicator directly with the empty state", () => {
  const list = (pending: boolean) => (
    <LoadingTransition
      loading={pending}
      fallback={<ListLoading label="Preparing your tracks" />}
    >
      No tracks
    </LoadingTransition>
  );
  const { container, rerender } = render(list(true));
  expect(
    screen.getByRole("status", { name: "Preparing your tracks" }),
  ).toBeVisible();
  rerender(list(false));
  expect(screen.getByText("No tracks")).toBeVisible();
  expect(container.querySelector("[data-list-loading]")).toBeNull();
});

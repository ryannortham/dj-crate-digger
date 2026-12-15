import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { LibraryTrackSkeleton } from "./library-track-row";

afterEach(cleanup);

it("renders continuation track skeletons without duplicating the desktop heading", () => {
  const { container } = render(
    <LibraryTrackSkeleton
      count={3}
      showHeading={false}
      label="Loading more tracks"
    />,
  );
  const status = screen.getByRole("status", { name: "Loading more tracks" });
  expect(status.textContent).toBe("Loading more tracks…");
  expect(container.querySelector(".list-heading")).toBeNull();
  expect(container.querySelectorAll(".track-row-skeleton")).toHaveLength(3);
});

it("renders mobile continuation skeletons with accessible status text", () => {
  const { container } = render(
    <LibraryTrackSkeleton
      mobile
      count={2}
      showHeading={false}
      label="Loading more tracks"
    />,
  );
  const status = screen.getByRole("status", { name: "Loading more tracks" });
  expect(status.textContent).toBe("Loading more tracks…");
  expect(container.querySelectorAll(".track-row-skeleton")).toHaveLength(2);
});

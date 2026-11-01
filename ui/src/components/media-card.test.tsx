import { afterEach, expect, it } from "vitest";
import { cleanup, render } from "@testing-library/react";
import { MediaCard } from "./media-card";

afterEach(cleanup);

it("keeps configured fact groups and control regions when loading changes", () => {
  const props = {
    layout: "collection" as const,
    identity: <button type="button">Play track</button>,
    facts: [
      { label: "Plays", value: 0 },
      { label: "Added", value: "31 Oct" },
    ],
    metadata: [{ label: "Genre", value: "House" }],
  };
  const { container, rerender, queryByRole, getByText } = render(
    <MediaCard {...props} loading />,
  );
  const groups = () =>
    Array.from(container.querySelectorAll("dl"), (group) => ({
      className: group.className,
      labels: Array.from(
        group.querySelectorAll("dt"),
        (label) => label.textContent,
      ),
    }));
  const loadingGroups = groups();
  expect(queryByRole("button")).toBeNull();
  expect(container.querySelectorAll("dd [data-slot='skeleton']")).toHaveLength(
    3,
  );
  expect(container.querySelector(".profile-song-layout")).not.toBeNull();
  rerender(<MediaCard {...props} />);
  expect(groups()).toEqual(loadingGroups);
  expect(getByText("0")).toBeTruthy();
  expect(queryByRole("button", { name: "Play track" })).not.toBeNull();
  expect(container.querySelector("[aria-busy]")).toBeNull();
});

it.each([
  ["history", ".dig-history-add-skeleton", 1],
  ["artist", ".person-add-skeleton", 1],
  ["deck", ".review-actions", 1],
  ["recommendation", ".review-actions", 3],
] as const)(
  "reserves %s controls without mounting live actions while loading",
  (layout, selector, count) => {
    const { container, rerender } = render(
      <MediaCard
        layout={layout}
        loading
        actions={() => {
          throw new Error("Loading must not render live controls");
        }}
      />,
    );
    expect(
      container
        .querySelector(selector)
        ?.querySelectorAll("[data-slot='skeleton']"),
    ).toHaveLength(count);
    rerender(
      <MediaCard
        layout={layout}
        actions={(className) => (
          <button type="button" className={className}>
            Act
          </button>
        )}
      />,
    );
    expect(container.querySelector("button")?.textContent).toBe("Act");
  },
);

it("renders compact cards as list items and omits absent controls", () => {
  const { container } = render(
    <ul>
      <MediaCard layout="compact" loading />
    </ul>,
  );
  expect(
    container.querySelector("ul > li[data-media-card='compact']"),
  ).not.toBeNull();
  expect(container.querySelector(".dig-track-result")).toBeNull();
  expect(container.querySelector(".track-title, .row-cover")).toBeNull();
});

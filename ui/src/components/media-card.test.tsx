import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { MediaCard } from "./media-card";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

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

it.each(["2 sets", undefined])(
  "reserves a separate portrait summary slot for %s",
  (summary) => {
    const { getByRole } = render(
      <MediaCard
        layout="portrait"
        summary={summary}
        actions={(className) => (
          <button className={className} type="button">
            Select
          </button>
        )}
      />,
    );
    const slot = getByRole("button").previousElementSibling;
    expect(slot).toHaveClass("portrait-card-summary");
    expect(slot?.textContent).toBe(summary ?? "");
  },
);

it("keeps the portrait layout while replacing placeholders with interactive content", () => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  const props = {
    layout: "portrait" as const,
    person: { name: "Walker & Royce" },
    identity: <a href="/artists/1">Walker &amp; Royce</a>,
    summary: <span>2 sets</span>,
    actions: vi.fn((className: string) => (
      <button className={className} type="button">
        Select
      </button>
    )),
    footer: <button type="button">Retry</button>,
  };
  const view = render(<MediaCard {...props} loading />);
  const identity = view.container.querySelector(".portrait-card-identity");
  const tools = view.container.querySelector(".portrait-card-tools");
  expect(identity?.querySelector(".person-card-image")).toHaveAttribute(
    "data-slot",
    "skeleton",
  );
  expect(tools?.querySelector(".portrait-card-action")).toHaveAttribute(
    "data-slot",
    "skeleton",
  );
  expect(props.actions).not.toHaveBeenCalled();
  expect(view.container.querySelector("button, a")).toBeNull();
  expect(view.queryByText("2 sets")).toBeNull();
  view.rerender(<MediaCard {...props} />);
  expect(identity).toContainElement(
    view.getByRole("link", { name: "Walker & Royce" }),
  );
  expect(tools).toContainElement(view.getByRole("button", { name: "Select" }));
  expect(tools).toContainElement(view.getByText("2 sets"));
  expect(view.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  expect(view.container.querySelector("[data-slot='skeleton']")).toBeNull();
});

it("keeps the full artist target independent of the pickaxe", () => {
  const open = vi.fn();
  const toggle = vi.fn();
  const props = {
    layout: "portrait" as const,
    identity: "Both",
    selection: <button type="button" aria-label="Both" onClick={open} />,
    actions: (className: string) => (
      <button type="button" className={className} onClick={toggle}>
        Add
      </button>
    ),
  };
  const view = render(<MediaCard {...props} loading />);
  expect(view.queryByRole("button")).toBeNull();
  view.rerender(<MediaCard {...props} />);
  fireEvent.click(view.getByRole("button", { name: "Add" }));
  expect(toggle).toHaveBeenCalledOnce();
  expect(open).not.toHaveBeenCalled();
  const target = view.getByRole("button", { name: "Both" });
  expect(target).toHaveClass("portrait-card-select");
  fireEvent.click(target);
  expect(open).toHaveBeenCalledOnce();
  expect(toggle).toHaveBeenCalledOnce();
});

it("reserves cover geometry and renders one action and a full-width detail region", () => {
  const actions = vi.fn((className: string) => (
    <button type="button" className={className}>
      Progress
    </button>
  ));
  const props = {
    layout: "cover" as const,
    identity: "Hands Up",
    summary: "Enei",
    artwork: <span>Artwork</span>,
    actions,
    footer: <div>Job details</div>,
  };
  const view = render(<MediaCard {...props} loading />);
  expect(view.queryByRole("button")).toBeNull();
  expect(view.queryByText("Job details")).toBeNull();
  expect(actions).not.toHaveBeenCalled();
  expect(
    view.container.querySelector(".cover-card-artwork [data-slot='skeleton']"),
  ).toBeTruthy();
  view.rerender(<MediaCard {...props} />);
  expect(actions).toHaveBeenCalledOnce();
  expect(view.getByRole("button", { name: "Progress" })).toHaveClass(
    "cover-card-action",
  );
  expect(view.getByText("Job details").parentElement).toHaveClass(
    "cover-card-footer",
  );
  view.rerender(
    <MediaCard
      layout="cover"
      as="button"
      identity="Play Hands Up"
      aria-current
    />,
  );
  expect(view.getByRole("button", { name: "Play Hands Up" })).toHaveAttribute(
    "aria-current",
    "true",
  );
});

import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { Artwork, Cover, Portrait } from "./artwork";
import { TooltipProvider } from "./ui/tooltip";

afterEach(cleanup);
it("keeps the overlay through image download and removes it on load", () => {
  const view = render(<Artwork name="Cover" pending />);
  expect(view.container.querySelector(".artwork-spinner")).not.toBeNull();
  view.rerender(<Artwork name="Cover" pending={false} />);
  expect(view.container.querySelector(".artwork-spinner")).toBeNull();
  view.rerender(
    <Artwork
      key="download"
      name="Cover"
      url="https://resources.tidal.com/images/download/320x320.jpg"
    />,
  );
  expect(view.container.querySelector(".artwork-spinner")).not.toBeNull();
  fireEvent.load(view.container.querySelector("img")!);
  expect(view.container.querySelector(".artwork-spinner")).toBeNull();
  expect(
    view.container.querySelector(".artwork")?.getAttribute("data-artwork"),
  ).toBe("ready");
});
it("keeps spinning through the fallback rendition, then stops on a failed download", () => {
  const view = render(
    <Artwork
      name="Broken"
      pending
      url="https://resources.tidal.com/images/broken/320x320.jpg"
    />,
  );
  fireEvent.error(view.container.querySelector("img")!);
  expect(view.container.querySelector("img")?.getAttribute("src")).toContain(
    "160x160.jpg",
  );
  expect(view.container.querySelector(".artwork-spinner")).not.toBeNull();
  fireEvent.error(view.container.querySelector("img")!);
  expect(view.container.querySelector(".artwork-spinner")).toBeNull();
  expect(
    view.container.querySelector(".artwork")?.getAttribute("data-artwork"),
  ).toBe("missing");
});

it("uses the same cover at the smaller size when its first rendition fails", () => {
  const url = "https://resources.tidal.com/images/recover/320x320.jpg";
  const { container } = render(<Artwork name="Recover" url={url} />);
  expect(container.querySelector("img")).toHaveAttribute("src", url);
  fireEvent.error(container.querySelector("img")!);
  const fallback = container.querySelector("img")!;
  expect(fallback).toHaveAttribute("src", url.replace("320x320", "160x160"));
  fireEvent.load(fallback);
  expect(container.querySelector(".artwork")).toHaveAttribute(
    "data-artwork",
    "ready",
  );
  expect(container.querySelector(".artwork-spinner")).toBeNull();
});

it("keeps the branded not-found artwork behind the spinner for covers and portraits", () => {
  const url = "https://resources.tidal.com/images/pending/320x320.jpg";
  const { container } = render(
    <TooltipProvider>
      <Cover
        track={{
          track_id: 9,
          title: "Posra (VIP)",
          artist: "skantia",
          links: [{ provider: "tidal", artwork_url: url }],
        }}
      />
      <Portrait
        person={{
          person_id: 4,
          name: "Chase & Status",
          artwork: [{ provider: "tidal", url }],
        }}
      />
    </TooltipProvider>,
  );
  for (const selector of [".track-artwork", ".portrait"]) {
    const artwork = container.querySelector<HTMLElement>(selector)!;
    expect(artwork).toHaveAttribute("data-artwork", "loading");
    expect(artwork.style.getPropertyValue("--art-hue")).toBe("");
    expect(artwork.textContent).toBe("");
    expect(artwork.querySelector(".artwork-fallback-mark")).toHaveAttribute(
      "viewBox",
      "-0.806142 0.386246 21.333333 21.333333",
    );
    expect(artwork.querySelector(".artwork-spinner")).not.toBeNull();
  }
});

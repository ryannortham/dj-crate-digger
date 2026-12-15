import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { Artwork, Cover, Portrait } from "./artwork";
import { ArtworkMural } from "./artwork-mural";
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

it("marks artwork for reveal when transitioning from placeholder to ready and clears on animation end", () => {
  const url = "https://resources.tidal.com/images/reveal-load/320x320.jpg";
  const { container } = render(<Artwork name="Reveal" url={url} />);
  const artwork = container.querySelector<HTMLElement>(".artwork")!;
  expect(artwork).toHaveAttribute("data-artwork", "loading");
  expect(artwork).not.toHaveAttribute("data-artwork-reveal");

  const img = container.querySelector("img")!;
  fireEvent.load(img);
  expect(artwork).toHaveAttribute("data-artwork", "ready");
  expect(artwork).toHaveAttribute("data-artwork-reveal", "true");

  const end = new Event(
    "AnimationEvent" in window ? "animationend" : "webkitAnimationEnd",
    { bubbles: true },
  );
  Object.defineProperty(end, "animationName", { value: "artwork-reveal" });
  fireEvent(img, end);
  expect(artwork).not.toHaveAttribute("data-artwork-reveal");

  // Initial mount with an already-cached URL renders ready without re-animating.
  const cached = render(<Artwork name="Reveal" url={url} />);
  const cachedArtwork =
    cached.container.querySelector<HTMLElement>(".artwork")!;
  expect(cachedArtwork).toHaveAttribute("data-artwork", "ready");
  expect(cachedArtwork).not.toHaveAttribute("data-artwork-reveal");
});

it("keeps Cover and Portrait mounted and reveals smoothly when artwork arrives later", () => {
  const coverUrl = "https://resources.tidal.com/images/late-cover/320x320.jpg";
  const portraitUrl =
    "https://resources.tidal.com/images/late-portrait/320x320.jpg";

  // Pre-warm the recovered cache for the portrait URL so we verify cached late arrivals also reveal.
  const warm = render(<Artwork name="Warm" url={portraitUrl} />);
  fireEvent.load(warm.container.querySelector("img")!);
  warm.unmount();

  const view = render(
    <TooltipProvider>
      <Cover
        track={{
          track_id: 21,
          title: "Late Cover",
          artist: "Producer",
          links: [],
        }}
      />
      <Portrait person={{ person_id: 31, name: "Late Artist" }} />
    </TooltipProvider>,
  );
  const coverNode = view.container.querySelector(".track-artwork")!;
  const portraitNode = view.container.querySelector(".portrait")!;
  expect(coverNode).toHaveAttribute("data-artwork", "missing");
  expect(portraitNode).toHaveAttribute("data-artwork", "missing");

  view.rerender(
    <TooltipProvider>
      <Cover
        track={{
          track_id: 21,
          title: "Late Cover",
          artist: "Producer",
          links: [{ provider: "tidal", artwork_url: coverUrl }],
        }}
      />
      <Portrait
        person={{
          person_id: 31,
          name: "Late Artist",
          artwork: [{ provider: "tidal", url: portraitUrl }],
        }}
      />
    </TooltipProvider>,
  );

  // Same DOM nodes remain mounted so CSS transitions are not lost to remounting.
  expect(view.container.querySelector(".track-artwork")).toBe(coverNode);
  expect(view.container.querySelector(".portrait")).toBe(portraitNode);

  // Cached portrait transitions from placeholder to ready with reveal enabled.
  expect(portraitNode).toHaveAttribute("data-artwork", "ready");
  expect(portraitNode).toHaveAttribute("data-artwork-reveal", "true");

  // Uncached cover downloads, then reveals on load.
  expect(coverNode).toHaveAttribute("data-artwork", "loading");
  fireEvent.load(coverNode.querySelector("img")!);
  expect(coverNode).toHaveAttribute("data-artwork", "ready");
  expect(coverNode).toHaveAttribute("data-artwork-reveal", "true");
});

it("reveals mural tiles that arrive after mount even when already cached", () => {
  const initialUrl =
    "https://resources.tidal.com/images/mural-initial/320x320.jpg";
  const arrivedUrl =
    "https://resources.tidal.com/images/mural-arrived/320x320.jpg";

  for (const url of [initialUrl, arrivedUrl]) {
    const warm = render(<Artwork name="Warm" url={url} />);
    fireEvent.load(warm.container.querySelector("img")!);
    warm.unmount();
  }

  const view = render(
    <TooltipProvider>
      <ArtworkMural
        seed="mural-seed"
        portraits
        items={[
          { id: 1, name: "First", personId: 1, image: { url: initialUrl } },
          { id: 2, name: "Second", personId: 2 },
        ]}
      />
    </TooltipProvider>,
  );
  expect(
    view.container.querySelector('[data-person-id="1"] .artwork'),
  ).not.toHaveAttribute("data-artwork-reveal");

  view.rerender(
    <TooltipProvider>
      <ArtworkMural
        seed="mural-seed"
        portraits
        items={[
          { id: 1, name: "First", personId: 1, image: { url: initialUrl } },
          { id: 2, name: "Second", personId: 2, image: { url: arrivedUrl } },
        ]}
      />
    </TooltipProvider>,
  );
  expect(
    view.container.querySelector('[data-person-id="1"] .artwork'),
  ).not.toHaveAttribute("data-artwork-reveal");
  expect(
    view.container.querySelector('[data-person-id="2"] .artwork'),
  ).toHaveAttribute("data-artwork-reveal", "true");
});

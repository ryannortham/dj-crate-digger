import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MiniPlayer } from "./mini-player";
import { Transport } from "./transport";
import { TooltipProvider } from "./ui/tooltip";
import { coverSource, PlayerCoverContext, PlayingArtwork } from "./artwork";

const track = {
  track_id: 5,
  title: "Example track",
  artist: "Producer",
  links: [{ provider: "beatport", playback_mode: "preview" as const }],
  primary_genre: { id: 1, label: "Garage", basis: "personal" },
};

afterEach(cleanup);

it("keeps preview, pause, open and dismiss actions independent", () => {
  const play = vi.fn(),
    open = vi.fn(),
    dismiss = vi.fn();
  const view = (playing: boolean) => (
    <TooltipProvider>
      <MiniPlayer
        track={track}
        preview
        state={{ time: 13, duration: 90, playing, loading: false }}
        onOpen={open}
        onDismiss={dismiss}
      >
        <Transport preview playing={playing} loading={false} play={play} />
      </MiniPlayer>
    </TooltipProvider>
  );
  const { rerender } = render(view(true));
  const identity = screen.getByRole("button", {
    name: "Now playing: Example track",
  });
  expect(identity).toHaveTextContent("Producer");
  expect(identity).toHaveAttribute("aria-description", "Preview");
  expect(identity).not.toHaveTextContent(/Preview|·/);
  expect(screen.getByRole("progressbar")).toHaveValue(13);
  expect(screen.queryByRole("button", { name: "Dismiss player" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Pause" }));
  expect(play).toHaveBeenCalledOnce();
  expect(open).not.toHaveBeenCalled();
  rerender(view(false));
  fireEvent.click(screen.getByRole("button", { name: "Dismiss player" }));
  expect(dismiss).toHaveBeenCalledOnce();
  expect(open).not.toHaveBeenCalled();
  fireEvent.click(identity);
  expect(open).toHaveBeenCalledOnce();
});

it("uses the branded app mark fallback across the player and cover", () => {
  const { container } = render(
    <TooltipProvider>
      <PlayingArtwork track={track} />
    </TooltipProvider>,
  );
  const cover = container.querySelector<HTMLElement>(".hero-cover");
  expect(cover).toHaveAttribute("data-artwork", "missing");
  expect(cover?.style.getPropertyValue("--art-hue")).toBe("");
  expect(cover?.querySelector(".artwork-fallback-mark")).not.toBeNull();
  expect(
    container.querySelector(".record-sleeve .playing-art-mark"),
  ).not.toBeNull();
  expect(cover?.textContent).toBe("");
  expect(container.querySelector("img")).toBeNull();
});

it("keeps a display-only cover and clears its palette when pixel reads fail", () => {
  const src = "https://i1.sndcdn.com/cover-display-only.jpg";
  const publish = vi.fn();
  const current = {
    ...track,
    links: [{ ...track.links[0], artwork_url: src }],
  };
  const { container } = render(
    <TooltipProvider>
      <PlayerCoverContext value={publish}>
        <PlayingArtwork track={current} player />
      </PlayerCoverContext>
    </TooltipProvider>,
  );
  const image = () => container.querySelector("img")!;
  expect(image()).toHaveAttribute("crossorigin", "anonymous");
  fireEvent.error(image());
  expect(image()).not.toHaveAttribute("crossorigin");
  expect(image()).toHaveAttribute("src", src);
  fireEvent.load(image());
  expect(publish).toHaveBeenCalledWith({ src, pixels: null });
  expect(container.querySelector(".hero-cover")).toHaveAttribute(
    "data-artwork",
    "ready",
  );
  fireEvent.error(image());
  expect(coverSource(current)).toBeUndefined();
});

it("blocks transport while a track loads and disables unavailable directions", () => {
  const play = vi.fn(),
    next = vi.fn();
  render(
    <TooltipProvider>
      <Transport loading playing={false} play={play} next={next} />
    </TooltipProvider>,
  );
  const button = screen.getByRole("button", { name: "Loading…" });
  expect(button).toBeDisabled();
  fireEvent.click(button);
  expect(play).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Previous track" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Next track" }));
  expect(next).toHaveBeenCalledOnce();
});

it("retries a stale Tidal response once before falling back to display only", () => {
  const src = "https://resources.tidal.com/images/stale/320x320.jpg";
  const current = {
    ...track,
    links: [{ ...track.links[0], artwork_url: src }],
  };
  const publish = vi.fn();
  const { container } = render(
    <TooltipProvider>
      <PlayerCoverContext value={publish}>
        <PlayingArtwork track={current} player />
      </PlayerCoverContext>
    </TooltipProvider>,
  );
  const image = () => container.querySelector("img")!;
  expect(image()).toHaveAttribute("src", src);
  fireEvent.error(image());
  expect(image()).toHaveAttribute("src", src + "?palette=1");
  expect(image()).toHaveAttribute("crossorigin", "anonymous");
  fireEvent.error(image());
  expect(image()).toHaveAttribute("src", src);
  expect(image()).not.toHaveAttribute("crossorigin");
  fireEvent.load(image());
  expect(publish).toHaveBeenCalledExactlyOnceWith({ src, pixels: null });
});

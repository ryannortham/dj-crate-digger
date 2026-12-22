import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useContext } from "react";
import { PlayerCoverContext } from "@/components/artwork";
import { PlayerPaletteProvider } from "./player-colours";
import PlayerMesh from "./player-backdrop";
import { blendPalette, preset } from "./player-palette";

const state = vi.hoisted(() => ({ speed: 0, reduced: false, mount: vi.fn() }));
vi.mock("@/hooks/use-media", () => ({ useMedia: () => state.reduced }));
vi.mock("@paper-design/shaders", async (load) => ({
  ...(await load<typeof import("@paper-design/shaders")>()),
  ShaderMount: class {
    canvasElement = document.createElement("canvas");
    constructor() {
      state.mount();
    }
    setSpeed(value: number) {
      state.speed = value;
    }
    setUniforms() {}
    dispose() {}
  },
}));

afterEach(() => {
  cleanup();
  Reflect.deleteProperty(document, "activeViewTransition");
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("renders during taps, defers swipes, coasts on pause and honours reduced motion", async () => {
  vi.useFakeTimers();
  const style = document.createElement("div").style;
  style.setProperty("--motion-progress", "320ms");
  vi.spyOn(window, "getComputedStyle").mockReturnValue(style);
  const track = { track_id: 1, title: "Track", artist: "Artist" };
  const audio = { current: null };
  const player = (playing: boolean) => (
    <PlayerMesh track={track} audio={audio} playing={playing} />
  );
  let finish!: () => void;
  const finished = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const types = new Set(["player"]);
  Object.defineProperty(document, "activeViewTransition", {
    configurable: true,
    value: { types, finished },
  });
  // A chevron tap needs the live mesh before the incoming page finishes fading.
  const tap = render(player(true));
  await act(async () => {});
  expect(state.mount).toHaveBeenCalledOnce();
  tap.unmount();
  state.mount.mockClear();
  types.clear();
  types.add("pull");
  const preview = render(player(true));
  preview.unmount();
  const view = render(player(true));
  await act(async () => {});
  expect(state.mount).not.toHaveBeenCalled();
  await act(async () => finish());
  expect(state.mount).toHaveBeenCalledOnce();
  vi.advanceTimersByTime(160);
  expect(state.speed).toBeCloseTo(0.5);
  vi.advanceTimersByTime(160);
  expect(state.speed).toBe(1);
  view.rerender(player(false));
  vi.advanceTimersByTime(160);
  expect(state.speed).toBeCloseTo(0.5);
  view.rerender(player(true));
  expect(state.speed).toBeCloseTo(0.5);
  vi.advanceTimersByTime(160);
  expect(state.speed).toBeCloseTo(0.75);
  state.reduced = true;
  view.rerender(player(true));
  expect(state.speed).toBe(0);
  vi.advanceTimersByTime(500);
  expect(state.speed).toBe(0);
});

it("starts a replacement colour transition from the visible blend", () => {
  const next = [...preset].reverse();
  const halfway = blendPalette(preset, next, 0.5);
  expect(halfway[0][0]).toBeCloseTo((preset[0][0] + next[0][0]) / 2);
  expect(blendPalette(halfway, preset, 0)).toEqual(halfway);
  expect(blendPalette(halfway, preset, 1)[0][0]).toBeCloseTo(preset[0][0]);
});

it("keeps the workspace accent across player changes and clears it on a missing cover", () => {
  let publish: React.ContextType<typeof PlayerCoverContext>;
  function Player() {
    publish = useContext(PlayerCoverContext);
    return null;
  }
  const a = "https://resources.tidal.com/images/a/320x320.jpg";
  const b = "https://resources.tidal.com/images/b/320x320.jpg";
  const player = (src?: string) => (
    <PlayerPaletteProvider
      track={{
        track_id: src === a ? 1 : 2,
        title: "Track",
        artist: "Artist",
        links: [{ provider: "tidal", artwork_url: src }],
      }}
    >
      <Player />
    </PlayerPaletteProvider>
  );
  const view = render(player(a));
  const accent = () =>
    document.documentElement.style.getPropertyValue("--cover-dark");
  const red = new Uint8ClampedArray([255, 0, 0, 255]);
  act(() => publish!({ src: a, pixels: red }));
  const first = accent();
  expect(first).toMatch(/^rgb/);
  expect(
    document.documentElement.style.getPropertyValue("--cover-light"),
  ).not.toBe(first);
  view.rerender(player(b));
  expect(accent()).toBe(first);
  act(() =>
    publish!({ src: b, pixels: new Uint8ClampedArray([0, 0, 255, 255]) }),
  );
  expect(accent()).toMatch(/^rgb/);
  expect(accent()).not.toBe(first);
  act(() => publish!({ src: b, pixels: null }));
  expect(accent()).toBe("");
  view.rerender(player(a));
  act(() => publish!({ src: a, pixels: red }));
  view.rerender(player());
  expect(accent()).toBe("");
});

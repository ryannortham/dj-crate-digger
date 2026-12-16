import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import PlayerMesh from "./player-backdrop";
import { blendPalette, preset } from "./player-palette";

const state = vi.hoisted(() => ({ speed: 0, reduced: false }));
vi.mock("@/hooks/use-media", () => ({ useMedia: () => state.reduced }));
vi.mock("@paper-design/shaders", async (load) => ({
  ...(await load<typeof import("@paper-design/shaders")>()),
  ShaderMount: class {
    canvasElement = document.createElement("canvas");
    setSpeed(value: number) {
      state.speed = value;
    }
    setUniforms() {}
    dispose() {}
  },
}));

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("coasts from the current speed, reverses on replay and honours reduced motion", () => {
  vi.useFakeTimers();
  const style = document.createElement("div").style;
  style.setProperty("--motion-progress", "320ms");
  vi.spyOn(window, "getComputedStyle").mockReturnValue(style);
  const track = { track_id: 1, title: "Track", artist: "Artist" };
  const audio = { current: null };
  const player = (playing: boolean) => (
    <PlayerMesh track={track} audio={audio} layout="bar" playing={playing} />
  );
  const view = render(player(true));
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

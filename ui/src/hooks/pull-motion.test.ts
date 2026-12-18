import { expect, it } from "vitest";
import { trackPull } from "./pull-motion";

it("commits a deliberate pull at 80px and ignores old momentum", () => {
  const pull = trackPull(0);
  pull.move(60, 40);
  expect(pull.release(60, 160)).toEqual({ commit: false, velocity: 0 });
  expect(pull.release(79, 310).commit).toBe(false);
  expect(pull.release(80, 330).commit).toBe(true);

  // A slow slide should reveal a neighbour without skipping too easily.
  expect(pull.releaseSlide(-100, 330, 390).commit).toBe(false);
  expect(pull.releaseSlide(-120, 330, 390).commit).toBe(true);
  expect(pull.releaseSlide(145, 330, 850).commit).toBe(true);
});

it("recognises a short flick after holding but ignores small movements", () => {
  const pull = trackPull(0);
  pull.move(15, 390);
  expect(pull.release(25, 400).commit).toBe(false);
  pull.move(38, 413);
  expect(pull.release(38, 423).commit).toBe(true);

  const single = trackPull(0);
  single.move(38, 500);
  expect(single.release(38, 510).commit).toBe(true);
  expect(single.release(38, 600).commit).toBe(false);

  for (const sign of [-1, 1]) {
    const slide = trackPull(0);
    slide.move(48 * sign, 500);
    slide.move(48 * sign, 500);
    expect(slide.releaseSlide(48 * sign, 510, 390).commit).toBe(true);
    expect(slide.releaseSlide(48 * sign, 650, 390).commit).toBe(false);
  }
});

it("cancels on a flick back or when dragged back below the threshold", () => {
  const pull = trackPull(0);
  pull.move(80, 160);
  pull.move(190, 260);
  expect(pull.release(110, 320).commit).toBe(false);
  expect(pull.release(50, 600).commit).toBe(false);
  expect(pull.releaseSlide(135, 320, 390).commit).toBe(false);
});

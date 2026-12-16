import { expect, it } from "vitest";
import { midrangeTwist } from "./player-twist";

it("twists the mesh at 10% from mids only, then settles in silence", () => {
  const twist = midrangeTwist(48000, 2048);
  const bins = new Float32Array(1024).fill(-Infinity);
  bins[3] = -6;
  bins[256] = -6;
  expect(twist(bins, 0.04)).toBe(0.1);
  bins[32] = -6;
  const attack = twist(bins, 0.04);
  expect(attack).toBeGreaterThan(0.1);
  let swirl = attack;
  for (let i = 0; i < 25; i++) swirl = twist(bins, 0.04);
  expect(swirl).toBeGreaterThan(0.12);
  expect(swirl).toBeLessThan(0.13);
  bins[32] = -Infinity;
  expect(twist(bins, 0.04)).toBeGreaterThan(attack);
  for (let i = 0; i < 120; i++) swirl = twist(bins, 0.04);
  expect(swirl).toBeCloseTo(0.1, 5);
});

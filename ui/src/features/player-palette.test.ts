import { expect, it } from "vitest";
import { coverPalette, preset } from "./player-palette";

function cover(...blocks: [number, number[]][]) {
  return new Uint8ClampedArray(
    blocks.flatMap(([count, rgba]) => Array<number[]>(count).fill(rgba).flat()),
  );
}

const red = [240, 35, 32, 255];
const blue = [15, 85, 230, 255];
const grey = [128, 129, 130, 255];

it("keeps missing, transparent and near-grey covers neutral", () => {
  expect(coverPalette(null, true)).toBe(preset);
  const pixels = cover([89, grey], [10, [255, 0, 0, 0]], [1, blue]);
  for (const dark of [true, false]) {
    for (const [r, g, b] of coverPalette(pixels, dark)) {
      expect(r).toBe(g);
      expect(g).toBe(b);
    }
  }
});

it("uses four shades of one hue when there is no distinct accent", () => {
  for (const dark of [true, false]) {
    const single = coverPalette(cover([100, blue]), dark);
    expect(new Set(single.map(([, g]) => g)).size).toBe(4);
    for (const [r, g, b] of single) {
      expect(b).toBeGreaterThan(Math.max(r, g));
    }
    // A nearby blue, a speck of red and a grey border cannot add a new hue.
    const noisy = cover(
      [70, blue],
      [15, [40, 105, 218, 255]],
      [1, red],
      [14, grey],
    );
    expect(coverPalette(noisy, dark)).toEqual(single);
  }
});

it("reserves exactly one stop for the strongest contrasting artwork hue", () => {
  for (const dark of [true, false]) {
    const base = coverPalette(cover([100, red]), dark);
    const accent = coverPalette(cover([100, blue]), dark);
    const pixels = cover([73, red], [22, blue], [5, [255, 210, 0, 255]]);
    expect(coverPalette(pixels, dark)).toEqual([
      accent[0],
      base[1],
      base[2],
      base[3],
    ]);
  }
});

it("groups related hues across 0° so a single swatch cannot outweigh the main colour", () => {
  const pink = [232, 63, 150, 255];
  const rose = [206, 28, 88, 255];
  const pixels = cover([32, pink], [30, rose], [38, blue]);
  const palette = coverPalette(pixels, true);
  expect(palette[0]).toEqual(coverPalette(cover([100, blue]), true)[0]);
  for (const [r, g, b] of palette.slice(1)) {
    expect(r).toBeGreaterThan(b);
    expect(b).toBeGreaterThan(g);
  }
});

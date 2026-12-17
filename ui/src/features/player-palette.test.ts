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

it("uses two stops for one contrasting artwork hue and ignores a third", () => {
  for (const dark of [true, false]) {
    const base = coverPalette(cover([100, red]), dark);

    const pixels = cover([73, red], [22, blue], [5, [255, 210, 0, 255]]);
    const palette = coverPalette(pixels, dark);
    expect(palette[1]).toEqual(base[1]);
    expect(palette[3]).toEqual(base[3]);
    expect(palette[0]).not.toEqual(palette[2]);
    for (const [r, g, b] of [palette[0], palette[2]]) {
      expect(b).toBeGreaterThan(Math.max(r, g));
    }
  }
});

it("groups related hues across 0° so a single swatch cannot outweigh the main colour", () => {
  const pink = [232, 63, 150, 255];
  const rose = [206, 28, 88, 255];
  const pixels = cover([32, pink], [30, rose], [38, blue]);
  const palette = coverPalette(pixels, true);
  for (const [r, g, b] of [palette[0], palette[2]]) {
    expect(b).toBeGreaterThan(Math.max(r, g));
  }
  for (const [r, g, b] of [palette[1], palette[3]]) {
    expect(r).toBeGreaterThan(b);
    expect(b).toBeGreaterThan(g);
  }
});

it("retains neutral backgrounds and only the strongest coloured detail in either theme", () => {
  for (const level of [0, 255]) {
    const paper = [level, level, level, 255];
    for (const dark of [true, false]) {
      const plain = coverPalette(cover([100, paper]), dark);
      const detail = coverPalette(
        cover([88, paper], [9, red], [3, blue]),
        dark,
      );
      expect(detail[1]).toEqual(plain[1]);
      expect(detail[3]).toEqual(plain[3]);
      for (const [r, g, b] of [detail[0], detail[2]]) {
        expect(r).toBeGreaterThan(Math.max(g, b));
      }
      const lettering = coverPalette(cover([98, paper], [2, red]), dark);
      expect(lettering).toEqual(detail);
    }
  }
});

it("keeps monochrome gradients distinct for black and white and adapts to the theme", () => {
  const black = cover([100, [0, 0, 0, 255]]);
  const white = cover([100, [255, 255, 255, 255]]);
  for (const pixels of [black, white]) {
    const day = coverPalette(pixels, false);
    const night = coverPalette(pixels, true);
    for (const [i, [r, g, b]] of day.entries()) {
      expect(r).toBe(g);
      expect(g).toBe(b);
      expect(r).toBeGreaterThan(night[i][0]);
    }
    for (const palette of [day, night]) {
      expect(palette[3][0] - palette[1][0]).toBeGreaterThan(0.25);
    }
  }
  for (const dark of [true, false]) {
    expect(coverPalette(black, dark)[1][0]).toBeLessThan(
      coverPalette(white, dark)[1][0],
    );
  }
  expect(coverPalette(null, false)[0][0]).toBeGreaterThan(preset[0][0]);
});

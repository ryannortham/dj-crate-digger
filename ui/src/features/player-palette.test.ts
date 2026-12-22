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
  expect(coverPalette(null, true).mesh).toBe(preset);
  const pixels = cover([89, grey], [10, [255, 0, 0, 0]], [1, blue]);
  for (const dark of [true, false]) {
    const { mesh, control, highlights } = coverPalette(pixels, dark);
    expect(highlights).toBeNull();
    for (const [r, g, b] of [...mesh, control]) {
      expect(r).toBe(g);
      expect(g).toBe(b);
    }
  }
});

it("keeps muted blue-grey artwork but leaves the controls on violet", () => {
  // Adjacent blue values straddle the 0.05 OKLab chroma threshold.
  const slate = [21, 34, 58, 255]; // 0.0492
  const blueTint = [21, 34, 59, 255]; // 0.0509
  for (const dark of [true, false]) {
    const muted = coverPalette(cover([100, slate]), dark);
    expect(muted.highlights).toBeNull();
    expect(muted.mesh[0][2]).toBeGreaterThan(muted.mesh[0][0]);
    const tinted = coverPalette(cover([100, blueTint]), dark);
    expect(tinted.highlights?.[dark ? "dark" : "light"]).toEqual(
      tinted.control,
    );

    // Test the selected accent, even when the dominant colour is vivid.
    expect(
      coverPalette(cover([80, red], [20, slate]), dark).highlights,
    ).toBeNull();
    const vivid = coverPalette(cover([80, slate], [20, red]), dark);
    expect(vivid.highlights?.[dark ? "dark" : "light"]).toEqual(vivid.control);
  }
});

it("uses four shades of one hue when there is no distinct accent", () => {
  for (const dark of [true, false]) {
    const single = coverPalette(cover([100, blue]), dark);
    expect(new Set(single.mesh.map(([, g]) => g)).size).toBe(4);
    for (const [r, g, b] of [...single.mesh, single.control]) {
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

it("keeps three base shades and reserves one stop for a real accent", () => {
  for (const dark of [true, false]) {
    const base = coverPalette(cover([100, red]), dark);

    const pixels = cover([73, red], [22, blue], [5, [255, 210, 0, 255]]);
    const { mesh: palette, control } = coverPalette(pixels, dark);
    if (dark) expect(control).toEqual(palette[3]);
    expect(control[2] - control[0]).toBeGreaterThan(0.5);
    expect(palette.slice(0, 3)).toEqual(base.mesh.slice(0, 3));
    const [r, g, b] = palette[3];
    expect(b).toBeGreaterThan(Math.max(r, g));
  }
});

it("groups related hues across 0° so a single swatch cannot outweigh the main colour", () => {
  const pink = [232, 63, 150, 255];
  const rose = [206, 28, 88, 255];
  const pixels = cover([32, pink], [30, rose], [38, blue]);
  const palette = coverPalette(pixels, true).mesh;
  const [redChannel, greenChannel, blueChannel] = palette[3];
  expect(blueChannel).toBeGreaterThan(Math.max(redChannel, greenChannel));
  for (const [r, g, b] of palette.slice(0, 3)) {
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
      expect(detail.mesh.slice(0, 3)).toEqual(plain.mesh.slice(0, 3));
      const [r, g, b] = detail.mesh[3];
      expect(detail.control[0]).toBeGreaterThan(detail.control[2]);
      expect(r).toBeGreaterThan(Math.max(g, b));
      const lettering = coverPalette(cover([98, paper], [2, red]), dark);
      expect(lettering).toEqual(detail);
    }
  }
});

it("keeps monochrome gradients distinct for black and white and adapts to the theme", () => {
  const black = cover([100, [0, 0, 0, 255]]);
  const white = cover([100, [255, 255, 255, 255]]);
  for (const pixels of [black, white]) {
    const day = coverPalette(pixels, false).mesh;
    const night = coverPalette(pixels, true).mesh;
    for (const [i, [r, g, b]] of day.entries()) {
      expect(r).toBe(g);
      expect(g).toBe(b);
      expect(r).toBeGreaterThan(night[i][0]);
    }
    for (const palette of [day, night]) {
      expect(palette[2][0] - palette[1][0]).toBeGreaterThan(0.25);
    }
  }
  for (const dark of [true, false]) {
    expect(coverPalette(black, dark).mesh[1][0]).toBeLessThan(
      coverPalette(white, dark).mesh[1][0],
    );
  }
  expect(coverPalette(null, false).mesh[0][0]).toBeGreaterThan(preset[0][0]);
});

import { expect, it } from "vitest";
import { portraitPlacement } from "./portrait-crop";
import type { PortraitCrop } from "./types";

const crop = (region: PortraitCrop["region"], faces = 1): PortraitCrop => ({
  aspect: 1,
  region,
  faces,
});

it("only changes vertical positioning, retaining the cover dimensions", () => {
  const high = portraitPlacement(crop([0.2, 0.05, 0.8, 0.3]), 320, 160);
  const low = portraitPlacement(crop([0.2, 0.6, 0.8, 0.9]), 320, 160);
  expect(Object.keys(high)).toEqual(["objectPosition"]);
  expect(high.objectPosition).toMatch(/^center /);
  expect(parseFloat(high.objectPosition.slice(7))).toBeLessThan(
    parseFloat(low.objectPosition.slice(7)),
  );
});

it("uses a gentle top bias for art without detected faces", () => {
  expect(portraitPlacement(crop([0, 0, 1, 1], 0), 320, 160)).toEqual({
    objectPosition: "center 30%",
  });
});

it("positions the union of duo heads without depending on their x coordinates", () => {
  expect(portraitPlacement(crop([0, 0.15, 1, 0.5], 2), 320, 160)).toEqual(
    portraitPlacement(crop([0.3, 0.15, 0.6, 0.5]), 320, 160),
  );
});

it("clamps the crop to the source edges and handles frames without vertical overflow", () => {
  expect(portraitPlacement(crop([0, 0, 1, 0.7]), 320, 160).objectPosition).toBe(
    "center 0%",
  );
  expect(portraitPlacement(crop([0, 0.9, 1, 1]), 320, 160).objectPosition).toBe(
    "center 100%",
  );
  expect(
    portraitPlacement(crop([0, 0.1, 1, 0.5]), 120, 250).objectPosition,
  ).toBe("center 50%");
});

it.each([
  [0.25, 0, 0.79, 0.67],
  [0.07, 0.167, 0.84, 0.607],
] as PortraitCrop["region"][])(
  "keeps the full head region visible at the consistent card width: %s",
  (...region) => {
    const placement = portraitPlacement(crop(region, 2), 220, 160);
    const top = -(parseFloat(placement.objectPosition.slice(7)) / 100) * 60;
    expect(top + region[1] * 220).toBeGreaterThanOrEqual(0);
    expect(top + region[3] * 220).toBeLessThanOrEqual(160);
  },
);

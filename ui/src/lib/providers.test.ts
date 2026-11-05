import { expect, it } from "vitest";
import { providerLabel } from "./providers";

it("prefers supplied labels and consistently falls back for known and unknown providers", () => {
  expect(providerLabel("tidal", "My catalogue")).toBe("My catalogue");
  expect(providerLabel("tidal")).toBe("Tidal");
  expect(providerLabel("beatport", "")).toBe("Beatport");
  expect(providerLabel("soundcloud")).toBe("SoundCloud");
  expect(providerLabel("custom")).toBe("custom");
});

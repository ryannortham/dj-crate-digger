import { expect, it } from "vitest";
import { validateName } from "./name-validation";

it.each([
  "",
  "  ",
  "\u200d",
  "A\x00B",
  "A\nB",
  "A\tB",
  "A\u2028B",
  "A\u202eB",
  "A\u200bB",
  "A\ud800B",
])("rejects unsafe or invisible names: %j", (value) => {
  expect(() => validateName(value, 120, "Genre name")).toThrow();
});

it.each([
  "Chase & Status",
  "Björk",
  "坂本龍一",
  "علي",
  "O'Flynn",
  "AC/DC",
  "👩‍🎤",
  '<img src=x onerror="alert(1)">',
])("preserves literal international names: %s", (value) => {
  expect(validateName(`  ${value}  `, 120, "Name")).toBe(value);
});

it("enforces the artist and genre limits", () => {
  expect(validateName("A".repeat(200), 200, "Artist name")).toHaveLength(200);
  expect(() => validateName("A".repeat(201), 200, "Artist name")).toThrow();
  expect(validateName("G".repeat(120), 120, "Genre name")).toHaveLength(120);
  expect(() => validateName("G".repeat(121), 120, "Genre name")).toThrow();
});

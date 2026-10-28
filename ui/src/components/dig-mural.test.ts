import { expect, it } from "vitest";
import { muralLayout } from "./dig-mural";

const people = Array.from({ length: 20 }, (_, index) => ({
  person_id: index + 1,
  name: `Artist ${index + 1}`,
  artwork: [{ url: `https://resources.tidal.com/images/${index}/320x320.jpg` }],
}));

it("keeps a dig's arrangement stable across reordered reads and changes it for a new dig", () => {
  const original = muralLayout(people, "first dig");
  expect(muralLayout([...people].reverse(), "first dig")).toEqual(original);
  expect(muralLayout(people, "next dig")).not.toEqual(original);
  expect(original.portraits).toHaveLength(16);
});

it("fills the square without gaps, overlapping tiles or narrow crops for every artist count", () => {
  for (let count = 1; count <= 16; count++) {
    for (let seed = 0; seed < 20; seed++) {
      const { frame, tiles } = muralLayout(
        people.slice(0, count),
        String(seed),
      );
      expect(new Set(frame.flat()).size).toBe(count);
      expect(frame.flat().every((cell) => cell >= 1 && cell <= count)).toBe(
        true,
      );
      for (let id = 1; id <= count; id++) {
        const cells = frame.flatMap((row, y) =>
          row.flatMap((value, x) => (value === id ? [{ x, y }] : [])),
        );
        const width =
          Math.max(...cells.map((cell) => cell.x)) -
          Math.min(...cells.map((cell) => cell.x)) +
          1;
        const height =
          Math.max(...cells.map((cell) => cell.y)) -
          Math.min(...cells.map((cell) => cell.y)) +
          1;
        expect(cells.length).toBe(width * height);
        expect(tiles[id - 1]).toEqual({
          x: Math.min(...cells.map((cell) => cell.x)),
          y: Math.min(...cells.map((cell) => cell.y)),
          width,
          height,
        });
        expect(width / height).toBeGreaterThanOrEqual(0.5);
        expect(width / height).toBeLessThanOrEqual(2);
      }
    }
  }
});

it("omits missing and untrusted artwork and retains the remaining artist order on removal", () => {
  const before = muralLayout(people.slice(0, 8), "dig");
  const removed = before.portraits[3].person.person_id;
  const after = muralLayout(
    [
      ...people.slice(0, 8).filter((person) => person.person_id !== removed),
      { name: "Missing" },
      {
        name: "Untrusted",
        artwork: [{ url: "https://other.test/portrait.jpg" }],
      },
    ],
    "dig",
  );
  expect(after.portraits.map(({ person }) => person.person_id)).toEqual(
    before.portraits
      .map(({ person }) => person.person_id)
      .filter((id) => id !== removed),
  );
  expect(muralLayout([], "dig").portraits).toEqual([]);
});

it("keeps a featured portrait and varied tile sizes in a full dig", () => {
  for (let seed = 0; seed < 20; seed++) {
    const { frame } = muralLayout(people.slice(0, 14), String(seed));
    const areas = Array.from(
      { length: 14 },
      (_, index) => frame.flat().filter((cell) => cell === index + 1).length,
    );
    expect(Math.max(...areas)).toBe(64);
    expect(new Set(areas).size).toBeGreaterThanOrEqual(3);
  }
});

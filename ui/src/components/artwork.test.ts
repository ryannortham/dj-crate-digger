import { expect, it } from "vitest";
import { artworkSources, artworkUrl } from "./artwork";
it.each([
  "https://evil.test/image.jpg",
  "https://resources.tidal.com.evil.test/image.jpg",
  "https://user@resources.tidal.com/image.jpg",
  "http://resources.tidal.com/image.jpg",
])("does not load untrusted artwork %s", (url) =>
  expect(artworkUrl(url)).toBeNull(),
);
it("only retries the same image at a smaller size", () => {
  expect(
    artworkSources("https://resources.tidal.com/images/abc/320x320.jpg"),
  ).toEqual([
    "https://resources.tidal.com/images/abc/320x320.jpg",
    "https://resources.tidal.com/images/abc/160x160.jpg",
  ]);
});

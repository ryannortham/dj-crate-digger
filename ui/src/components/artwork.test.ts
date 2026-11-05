import { expect, it } from "vitest";
import { artworkSources, artworkUrl } from "./artwork";
it.each([
  "https://evil.test/image.jpg",
  "https://resources.tidal.com.evil.test/image.jpg",
  "https://user@resources.tidal.com/image.jpg",
  "http://resources.tidal.com/image.jpg",
  "https://i1.sndcdn.com.evil.test/artworks-example-t500x500.jpg",
  "https://user@i1.sndcdn.com/artworks-example-t500x500.jpg",
  "http://i1.sndcdn.com/artworks-example-t500x500.jpg",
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
it("loads SoundCloud covers and retries only a smaller rendition of the same artwork", () => {
  expect(
    artworkUrl("https://i1.sndcdn.com/artworks-example-t500x500.jpg"),
  ).toBe("https://i1.sndcdn.com/artworks-example-t500x500.jpg");
  expect(
    artworkSources("https://i2.sndcdn.com/artworks-example-t500x500.jpg"),
  ).toEqual([
    "https://i2.sndcdn.com/artworks-example-t500x500.jpg",
    "https://i2.sndcdn.com/artworks-example-large.jpg",
  ]);
});

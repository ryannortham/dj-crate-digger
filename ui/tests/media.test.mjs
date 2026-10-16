import test from "node:test";
import assert from "node:assert/strict";
import { artworkUrl, embedUrl, artworkSources } from "../src/media.js";

test("artwork and embeds only use verified origins and track paths", () => {
  assert.equal(artworkUrl("https://resources.tidal.com/images/a/320x320.jpg"), "https://resources.tidal.com/images/a/320x320.jpg");
  assert.equal(embedUrl("https://embed.tidal.com/tracks/7"), "https://embed.tidal.com/tracks/7");
  for (const value of [null, "javascript:alert(1)", "https://evil.test/tracks/7", "https://resources.tidal.com.evil.test/image", "https://name:pass@resources.tidal.com/image", "http://resources.tidal.com/image"])
    assert.equal(artworkUrl(value), null);
  for (const value of ["https://embed.tidal.com/other/7", "https://embed.tidal.com/tracks/7?token=secret", "https://user@embed.tidal.com/tracks/7", "https://embed.tidal.com/tracks/7#x", "https://evil.test/tracks/7"])
    assert.equal(embedUrl(value), null);
});

test("image recovery only tries the same saved image at a smaller size", () => {
  assert.deepEqual(artworkSources("https://resources.tidal.com/images/a/320x320.jpg"), [
    "https://resources.tidal.com/images/a/320x320.jpg",
    "https://resources.tidal.com/images/a/160x160.jpg",
  ]);
  assert.deepEqual(artworkSources("https://other.test/320x320.jpg"), []);
});

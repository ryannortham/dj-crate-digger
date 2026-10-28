import { FrameGrid } from "@egjs/react-grid";
import { Artwork, artworkUrl } from "@/components/artwork";
import type { Person } from "@/lib/types";

function hash(value: string) {
  let result = 2166136261;
  for (const char of value)
    result = Math.imul(result ^ char.charCodeAt(0), 16777619);
  result = Math.imul(result ^ (result >>> 16), 0x85ebca6b);
  result = Math.imul(result ^ (result >>> 13), 0xc2b2ae35);
  return (result ^ (result >>> 16)) >>> 0;
}

export function muralLayout(people: Person[], seed: string) {
  const portraits = people
    .map((person) => ({
      person,
      image: person.artwork?.find((image) => artworkUrl(image.url)),
      order: hash(`${seed}:${person.person_id ?? person.name}`),
    }))
    .filter((portrait) => portrait.image)
    .sort(
      (a, b) => a.order - b.order || a.person.name.localeCompare(b.person.name),
    )
    .slice(0, 16);
  let state = hash(seed);
  const random = () =>
    (state = (Math.imul(state, 1664525) + 1013904223) >>> 0) / 4294967296;
  const tiles = [{ x: 0, y: 0, width: 16, height: 16 }];
  while (tiles.length < portraits.length) {
    // Keep one large square; vary the surrounding groups instead of equalising every tile.
    const featured = tiles.findIndex(
      (tile) => tile.width === 8 && tile.height === 8,
    );
    const oversized = tiles.findIndex((tile) => tile.width * tile.height > 64);
    const candidates = tiles
      .map((tile, index) => ({
        index,
        score: random() * Math.sqrt(tile.width * tile.height),
      }))
      .filter(
        ({ index }) =>
          index !== featured &&
          Math.max(tiles[index].width, tiles[index].height) >= 4,
      );
    const index =
      oversized !== -1
        ? oversized
        : candidates.reduce((best, candidate) =>
            candidate.score > best.score ? candidate : best,
          ).index;
    const tile = tiles[index];
    const horizontal =
      tile.width > tile.height ||
      (tile.width === tile.height && random() > 0.5);
    const first = { ...tile };
    const second = { ...tile };
    if (horizontal) {
      first.width /= 2;
      second.width /= 2;
      second.x += first.width;
    } else {
      first.height /= 2;
      second.height /= 2;
      second.y += first.height;
    }
    tiles.splice(index, 1, first, second);
  }
  const frame = Array.from({ length: 16 }, () => Array<number>(16).fill(0));
  tiles.forEach((tile, index) => {
    for (let y = tile.y; y < tile.y + tile.height; y++) {
      for (let x = tile.x; x < tile.x + tile.width; x++)
        frame[y][x] = index + 1;
    }
  });
  if (random() > 0.5) {
    frame.forEach((row) => row.reverse());
    tiles.forEach((tile) => {
      tile.x = 16 - tile.x - tile.width;
    });
  }
  return { portraits, frame, tiles };
}

export function DigMural({ people, seed }: { people: Person[]; seed: string }) {
  const { portraits, frame, tiles } = muralLayout(people, seed);
  return (
    <div className="hero-cover dig-mural" aria-hidden="true" data-seed={seed}>
      {!!portraits.length && (
        <FrameGrid
          className="dig-mural-grid"
          frame={frame}
          gap={2}
          useResizeObserver
        >
          {portraits.map(({ person, image }, index) => (
            <div
              key={person.person_id ?? person.name}
              data-person-id={person.person_id}
              data-grid-skip="true"
              // Match FrameGrid's geometry before its asynchronous first layout.
              style={{
                position: "absolute",
                left: `calc(${(tiles[index].x / 16) * 100}% + ${tiles[index].x / 8}px)`,
                top: `calc(${(tiles[index].y / 16) * 100}% + ${tiles[index].y / 8}px)`,
                width: `calc(${(tiles[index].width / 16) * 100}% - ${2 - tiles[index].width / 8}px)`,
                height: `calc(${(tiles[index].height / 16) * 100}% - ${2 - tiles[index].height / 8}px)`,
              }}
            >
              <Artwork
                key={image!.url}
                name={person.name}
                url={image!.url}
                attribution={image!.provider_label || image!.provider}
                className="dig-mural-portrait"
              />
            </div>
          ))}
        </FrameGrid>
      )}
    </div>
  );
}

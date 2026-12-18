// Only follow resources rewritten by the authenticated relay. Never pass a
// provider URL, a different recording or an unchecked variant to the player.
const MAX_BYTES = 4 * 1024 * 1024;
const PLAYLIST_BYTES = 256 * 1024;
const SEGMENTS = 3;
export const MAX_AUDIO_BYTES = 32 * 1024 * 1024;

function relayResource(root: URL, value: string, base = root.href) {
  const target = new URL(value, base);
  if (
    target.origin !== location.origin ||
    target.pathname !== root.pathname ||
    target.searchParams.get("provider") !== root.searchParams.get("provider") ||
    !target.searchParams.get("resource")
  )
    throw new Error("Invalid HLS resource.");
  return target.href;
}

async function read(target: string, signal: AbortSignal, limit: number) {
  const response = await fetch(target, {
    signal,
    credentials: "same-origin",
    redirect: "error",
    headers: { "X-Crate-Digger-Web": "1" },
  });
  if (!response.ok || !response.body)
    throw new Error("HLS resource unavailable.");
  const reader = response.body.getReader();
  const chunks: Uint8Array<ArrayBuffer>[] = [];
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      limit -= value.byteLength;
      if (limit < 0) {
        await reader.cancel();
        throw new Error("HLS preload limit reached.");
      }
      chunks.push(value);
    }
    return new Blob(chunks);
  } finally {
    reader.releaseLock();
  }
}

async function playlist(
  root: URL,
  signal: AbortSignal,
  budget: { bytes: number },
) {
  const visited = new Set<string>();
  let target = root.href;
  while (visited.size < 3 && !visited.has(target)) {
    visited.add(target);
    const blob = await read(
      target,
      signal,
      Math.min(budget.bytes, PLAYLIST_BYTES),
    );
    budget.bytes -= blob.size;
    const text = await blob.text();
    if (!text.startsWith("#EXTM3U")) throw new Error("Invalid HLS playlist.");
    const lines = text
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    if (!text.includes("#EXT-X-STREAM-INF")) return { lines, target };
    const audio = lines.find(
      (line) =>
        line.startsWith("#EXT-X-MEDIA:") &&
        line.includes("TYPE=AUDIO") &&
        line.includes('URI="'),
    );
    const child =
      audio?.match(/URI="([^"]+)"/)?.[1] ||
      lines.find((line) => !line.startsWith("#"));
    if (!child) return;
    target = relayResource(root, child, target);
  }
}

export interface HlsMedia {
  parts: ArrayBuffer[];
  segments: string[];
  duration: number;
  init: boolean;
}

export async function preloadHls(
  url: string,
  signal: AbortSignal,
  count = SEGMENTS,
): Promise<HlsMedia | undefined> {
  const root = new URL(url, location.href);
  const budget = { bytes: MAX_BYTES };
  const list = await playlist(root, signal, budget);
  if (!list) return;
  const { lines, target } = list;
  // Native HLS or hls.js owns live, ranged and discontinuous playlists.
  if (
    !lines.includes("#EXT-X-ENDLIST") ||
    lines.some((line) =>
      /^#EXT-X-(BYTERANGE|DISCONTINUITY|KEY|SESSION-KEY|GAP|PART|SKIP)/.test(
        line,
      ),
    )
  )
    return;
  const maps = lines.filter((line) => line.startsWith("#EXT-X-MAP:"));
  const init = maps[0]?.match(/URI="([^"]+)"/)?.[1];
  if (
    maps.length &&
    (maps.length !== 1 || !init || maps[0].includes("BYTERANGE"))
  )
    return;
  const segments = lines
    .filter((line) => !line.startsWith("#"))
    .map((line) => relayResource(root, line, target));
  const durations = lines
    .filter((line) => line.startsWith("#EXTINF:"))
    .map((line) => parseFloat(line.slice(8)));
  if (
    !segments.length ||
    durations.length !== segments.length ||
    durations.some((n) => !Number.isFinite(n) || n <= 0)
  )
    return;
  const first = segments.slice(0, count);
  if (init) first.unshift(relayResource(root, init, target));
  const parts = [];
  for (const path of first) {
    const blob = await read(path, signal, budget.bytes);
    budget.bytes -= blob.size;
    parts.push(await blob.arrayBuffer());
  }
  return {
    parts,
    segments,
    duration: durations.reduce((a, b) => a + b, 0),
    init: !!init,
  };
}

export async function* hlsSegments(
  media: HlsMedia,
  signal: AbortSignal,
  activate: () => Promise<void>,
) {
  yield* media.parts;
  const start = media.parts.length - Number(media.init);
  if (start < media.segments.length) await activate();
  // Only active playback extends the cached prefix. Never cross a gap or
  // fetch additional segments just to populate the replay buffer.
  let size = media.parts.reduce((total, part) => total + part.byteLength, 0);
  for (const target of media.segments.slice(start)) {
    signal.throwIfAborted();
    const part = await (await read(target, signal, MAX_BYTES)).arrayBuffer();
    signal.throwIfAborted();
    size += part.byteLength;
    if (size <= MAX_AUDIO_BYTES) media.parts.push(part);
    yield part;
  }
}

export async function readAudioFile(response: Response, signal: AbortSignal) {
  if (!response.body) return;
  const length = Number(response.headers.get("Content-Length"));
  const reader = response.body.getReader();
  const chunks: Uint8Array<ArrayBuffer>[] = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_AUDIO_BYTES) {
        void reader.cancel().catch(() => undefined);
        return;
      }
      chunks.push(value);
    }
    if (!signal.aborted && size > 0 && (!length || length === size))
      return new Blob(chunks, {
        type: response.headers.get("Content-Type") || "audio/mpeg",
      });
  } finally {
    reader.releaseLock();
  }
}

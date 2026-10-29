// Warm the authenticated relay, so native HLS and hls.js share the same buffers.
const MAX_BYTES = 4 * 1024 * 1024;
const PLAYLIST_BYTES = 256 * 1024;
const SEGMENTS = 3;

export async function preloadHls(url: string, signal: AbortSignal) {
  const root = new URL(url, location.href);
  let remaining = MAX_BYTES;
  const visited = new Set<string>();
  const resourceUrl = (value: string, base: string) => {
    const target = new URL(value, base);
    if (
      target.origin !== location.origin ||
      target.pathname !== root.pathname ||
      target.searchParams.get("provider") !==
        root.searchParams.get("provider") ||
      !target.searchParams.get("resource")
    )
      throw new Error("Invalid HLS resource.");
    return target.href;
  };
  async function read(target: string, playlist: boolean) {
    const response = await fetch(target, {
      signal,
      credentials: "same-origin",
      headers: { "X-Crate-Digger-Web": "1" },
    });
    if (!response.ok || !response.body)
      throw new Error("HLS preload unavailable.");
    const reader = response.body.getReader();
    const chunks: Uint8Array<ArrayBuffer>[] = [];
    let size = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        remaining -= value.byteLength;
        size += value.byteLength;
        if (remaining < 0 || (playlist && size > PLAYLIST_BYTES)) {
          await reader.cancel();
          throw new Error("HLS preload limit reached.");
        }
        if (playlist) chunks.push(value);
      }
    } finally {
      reader.releaseLock();
    }
    return playlist ? new Blob(chunks).text() : "";
  }
  async function playlist(target: string, depth = 0): Promise<void> {
    if (depth > 2 || visited.has(target)) return;
    visited.add(target);
    const text = await read(target, true);
    if (!text.startsWith("#EXTM3U")) throw new Error("Invalid HLS playlist.");
    const lines = text
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    if (text.includes("#EXT-X-STREAM-INF")) {
      const audio = lines.find(
        (line) =>
          line.startsWith("#EXT-X-MEDIA:") &&
          line.includes("TYPE=AUDIO") &&
          line.includes('URI="'),
      );
      const child =
        audio?.match(/URI="([^"]+)"/)?.[1] ||
        lines.find((line) => !line.startsWith("#"));
      if (child) await playlist(resourceUrl(child, target), depth + 1);
      return;
    }
    // Live streams have no fixed upcoming beginning to buffer.
    if (!text.includes("#EXT-X-ENDLIST")) return;
    const init = lines
      .find((line) => line.startsWith("#EXT-X-MAP:"))
      ?.match(/URI="([^"]+)"/)?.[1];
    if (init) await read(resourceUrl(init, target), false);
    const segments = lines
      .filter((line) => !line.startsWith("#"))
      .slice(0, SEGMENTS);
    for (const segment of segments) {
      if (signal.aborted) return;
      await read(resourceUrl(segment, target), false);
    }
  }
  await playlist(root.href);
}

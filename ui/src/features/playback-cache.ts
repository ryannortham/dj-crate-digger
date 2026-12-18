import { mobileQuery } from "@/hooks/use-mobile";
import { readStorage, writeStorage } from "@/lib/api";
import { authEpoch, hasOwnerSession } from "@/lib/auth";
import type { HlsMedia } from "./playback-preload";

const maxBytes = 256 * 1024 * 1024;
const cleared = "crate-digger-audio-cleared";
const storeName = "audio";
let generation = 0;

export function cacheHeaders() {
  return window.matchMedia?.(mobileQuery)?.matches && crypto.subtle
    ? { "X-Playback-Cache": "1" }
    : undefined;
}

// Open a short-lived connection so clearing site data or upgrading in another
// tab cannot leave an obsolete database handle attached to the player.
function transaction<T>(
  run: (store: IDBObjectStore, done: (value: T) => void) => void,
) {
  return new Promise<T>((resolve, reject) => {
    const request = indexedDB.open("crate-digger-playback", 1);
    request.onupgradeneeded = () => {
      const store = request.result.createObjectStore(storeName);
      store.createIndex("recent", ["used", "size"]);
    };
    request.onerror = () =>
      reject(
        new Error("Could not open the playback cache.", {
          cause: request.error,
        }),
      );
    request.onsuccess = () => {
      const db = request.result;
      try {
        const tx = db.transaction(storeName, "readwrite");
        let result: T;
        tx.oncomplete = () => resolve(result);
        tx.onabort = () =>
          reject(new Error("Playback cache unavailable.", { cause: tx.error }));
        run(tx.objectStore(storeName), (value) => {
          result = value;
        });
      } catch (error) {
        reject(new Error("Playback cache unavailable.", { cause: error }));
      } finally {
        db.close();
      }
    };
  });
}

// Walk the small index, never the encrypted audio. Pruning in the same
// transaction as each write also bounds concurrent preloads from other tabs.
function prune(store: IDBObjectStore) {
  let bytes = 0;
  const request = store.index("recent").openKeyCursor(null, "prev");
  request.onsuccess = () => {
    const cursor = request.result;
    if (!cursor) return;
    const [, size] = cursor.key as number[];
    bytes += size;
    if (bytes > maxBytes) store.delete(cursor.primaryKey);
    cursor.continue();
  };
}

export function clearAudioCache() {
  generation++;
  writeStorage(cleared, String(Date.now()));
  return transaction<void>((store) => {
    store.clear();
  });
}

interface StoredAudio {
  used: number;
  size: number;
  iv: Uint8Array<ArrayBuffer>;
  header: string;
  body: Blob;
}

type Audio = { blob: Blob } | { hls: HlsMedia };
type Header =
  { type: string } | { duration: number; init: boolean; sizes: number[] };

function unpack(header: Header, bytes: ArrayBuffer): Audio {
  if ("type" in header) return { blob: new Blob([bytes], header) };
  let offset = 0;
  const parts = header.sizes.map((size) => {
    const start = offset;
    offset += size;
    return bytes.slice(start, offset);
  });
  return {
    hls: { duration: header.duration, init: header.init, parts, segments: [] },
  };
}

const encode = (value: string) => new TextEncoder().encode(value);

// The server provides a per-recording key only after preparation. Never
// persist it, the relay URL or any HLS resource identifiers.
export function deviceCache(secret: string) {
  const version = generation;
  const epoch = authEpoch();
  const expires = Date.now() + 30 * 60_000;
  const stamp = readStorage(cleared);
  const current = () =>
    version === generation &&
    epoch === authEpoch() &&
    hasOwnerSession() &&
    stamp === readStorage(cleared);
  const raw = Uint8Array.from(secret.match(/../g)!, (pair) =>
    parseInt(pair, 16),
  );
  const keys = Promise.all([
    crypto.subtle.digest("SHA-256", raw),
    crypto.subtle.importKey("raw", raw, "AES-GCM", false, [
      "encrypt",
      "decrypt",
    ]),
  ]);
  async function load() {
    const [id, key] = await keys;
    const row = await transaction<StoredAudio | undefined>((store, done) => {
      const request = store.get(id);
      request.onsuccess = () => {
        const record = request.result as StoredAudio | undefined;
        if (record) store.put({ ...record, used: Date.now() }, id);
        done(record);
      };
    });
    if (!row || !current()) return;
    const bytes = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: row.iv, additionalData: encode(row.header) },
      key,
      await row.body.arrayBuffer(),
    );
    if (current()) return unpack(JSON.parse(row.header) as Header, bytes);
  }

  async function save(audio: Audio) {
    if (!current()) return;
    const [id, key] = await keys;
    const header = JSON.stringify(
      "blob" in audio
        ? { type: audio.blob.type }
        : {
            duration: audio.hls.duration,
            init: audio.hls.init,
            sizes: audio.hls.parts.map((part) => part.byteLength),
          },
    );
    const plain = "blob" in audio ? audio.blob : new Blob(audio.hls.parts);
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const encrypted = await crypto.subtle.encrypt(
      { name: "AES-GCM", iv, additionalData: encode(header) },
      key,
      await plain.arrayBuffer(),
    );
    const body = new Blob([encrypted]);
    await transaction<void>((store) => {
      if (!current()) return;
      store.put({ used: Date.now(), size: body.size, iv, header, body }, id);
      prune(store);
    });
  }

  return {
    reusable: () => current() && Date.now() < expires,
    // A blocked database or a full disk must never hold up playback.
    read: () =>
      Promise.race([
        load().catch(() => undefined),
        new Promise<undefined>((resolve) => setTimeout(resolve, 500)),
      ]),
    write: (audio: Audio) => {
      void save(audio).catch(() => undefined);
    },
  };
}

export type DeviceCache = ReturnType<typeof deviceCache>;

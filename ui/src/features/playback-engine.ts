import {
  AudioTimeline,
  supportsTimeline,
  type TimelineInput,
} from "./audio-timeline";
import type { PreloadedPlayback } from "./playback-source";
import { fileInput, hlsInput } from "./media-formats";
import { preloadHls, type HlsMedia } from "./playback-preload";
export interface PlaybackPreparation {
  url?: string;
  media_id?: string;
  track_id?: number;
  provider?: string;
  label?: string;
  mode?: string;
  format?: string;
  codec?: string;
  attribution?: { uploader?: string; uploader_url?: string };
}
// An SDK adapter can supply its own transport. Only browser engines need to
// attach a URL to the shared audio element or participate in a timeline.
type Transport = EventTarget &
  Pick<
    HTMLMediaElement,
    | "play"
    | "pause"
    | "paused"
    | "ended"
    | "duration"
    | "currentTime"
    | "muted"
    | "volume"
    | "error"
  >;
export interface EngineSession {
  media: Transport;
  timeline?: AudioTimeline<PreloadedPlayback>;
  destroy(): void;
}
export interface WarmMedia {
  blob?: Blob;
  hls?: HlsMedia;
}
interface OpenRequest {
  result: PlaybackPreparation;
  element: HTMLAudioElement;
  signal: AbortSignal;
  warm?: WarmMedia;
  startPosition: number;
}
export interface PlaybackEngine {
  preload?(
    result: PlaybackPreparation,
    signal: AbortSignal,
  ): Promise<WarmMedia | undefined>;
  prepare?(
    result: PlaybackPreparation,
    signal: AbortSignal,
  ): Promise<WarmMedia | undefined>;
  timeline?(
    result: PlaybackPreparation,
    warm?: WarmMedia,
  ): TimelineInput | undefined;
  open(request: OpenRequest): Promise<EngineSession> | EngineSession;
}

function relayUrl(result: PlaybackPreparation) {
  if (!result.url || result.format === "managed")
    throw new Error("Missing playback relay.");
  return result.url;
}

function nativeSession({ element, result, warm }: OpenRequest): EngineSession {
  const url = warm?.blob ? URL.createObjectURL(warm.blob) : undefined;
  element.src = url ?? relayUrl(result);
  return {
    media: element,
    destroy() {
      if (url) URL.revokeObjectURL(url);
    },
  };
}

async function openHls(request: OpenRequest): Promise<EngineSession> {
  const { element, signal, result, startPosition } = request;
  if (element.canPlayType("application/vnd.apple.mpegurl"))
    return nativeSession(request);
  const { default: Hls } = await import("hls.js");
  signal.throwIfAborted();
  if (!Hls.isSupported())
    throw new Error("This browser does not support HLS audio playback.");
  const expected = new URL(relayUrl(result), location.href).pathname;
  const engine = new Hls({
    startPosition,
    xhrSetup: (xhr, url) => {
      const target = new URL(url, location.href);
      if (
        target.origin !== location.origin ||
        target.pathname !== expected ||
        target.searchParams.get("provider") !== result.provider
      )
        throw new Error("Invalid HLS resource.");
      xhr.setRequestHeader("X-Crate-Digger-Web", "1");
    },
  });
  let disposed = false;
  const readyPromise = new Promise<void>((resolve, reject) => {
    let ready = false;
    const aborted = () => {
      destroy();
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal.addEventListener("abort", aborted, {
      once: true,
    });
    engine.once(Hls.Events.MANIFEST_PARSED, () => {
      ready = true;
      signal.removeEventListener("abort", aborted);
      resolve();
    });
    engine.on(Hls.Events.ERROR, (_, data) => {
      if (!data.fatal || disposed) return;
      if (ready) element.dispatchEvent(new Event("error"));
      else {
        signal.removeEventListener("abort", aborted);
        reject(new Error("The HLS audio stream could not be loaded."));
        element.dispatchEvent(new Event("error"));
      }
    });
    engine.loadSource(relayUrl(result));
    engine.attachMedia(element);
  });
  function destroy() {
    if (disposed) return;
    disposed = true;
    engine.destroy();
  }
  try {
    await readyPromise;
    return { media: element, destroy };
  } catch (error) {
    destroy();
    throw error;
  }
}

const fileEngine: PlaybackEngine = {
  preload: preloadFile,
  timeline: (result, warm) =>
    fileInput(result.codec, warm?.blob ?? relayUrl(result)),
  open: nativeSession,
};
const hlsEngine: PlaybackEngine = {
  async preload(result, signal) {
    const hls = await preloadHls(relayUrl(result), signal);
    return hls ? { hls } : undefined;
  },
  async prepare(result, signal) {
    if (result.codec !== "aac") return;
    const hls = await preloadHls(relayUrl(result), signal, 1);
    return hls ? { hls } : undefined;
  },
  timeline: (result, warm) =>
    result.codec === "aac" ? hlsInput(warm?.hls) : undefined,
  open: openHls,
};

// Registration is by playback format, not the catalogue that supplied it.
const playbackEngines = new Map<string, PlaybackEngine>([
  ["audio", fileEngine],
  ["hls", hlsEngine],
]);
// Managed adapters receive the authorised catalogue ID directly. They never
// participate in speculative media downloads or browser timeline conversion.
export const managedPlayers = new Map<string, Pick<PlaybackEngine, "open">>();
export function engineFor(
  result: PlaybackPreparation,
): PlaybackEngine | undefined {
  if (result.format === "managed")
    return result.provider ? managedPlayers.get(result.provider) : undefined;
  return playbackEngines.get(result.format ?? "audio");
}

export async function openPlayback(
  request: OpenRequest,
  retry?: () => void,
): Promise<EngineSession> {
  const { result, signal, element } = request;
  const engine = engineFor(result);
  if (!engine) throw new Error("Unsupported playback format.");
  if (retry && engine.timeline && typeof MediaSource !== "undefined") {
    const warm =
      request.warm ??
      (await engine.prepare?.(result, signal).catch(() => undefined));
    signal.throwIfAborted();
    const input = engine.timeline(result, warm);
    if (supportsTimeline(input)) {
      const timeline = new AudioTimeline<PreloadedPlayback>(
        element,
        input,
        retry,
      );
      return { media: element, timeline, destroy: () => timeline.destroy() };
    }
  }
  const session = await engine.open(request);
  if (signal.aborted) {
    session.destroy();
    signal.throwIfAborted();
  }
  if (session.media === element) return session;
  // An external transport reports the same events to the existing controls.
  const events = new AbortController();
  for (const type of [
    "play",
    "playing",
    "pause",
    "timeupdate",
    "durationchange",
    "loadedmetadata",
    "ended",
    "error",
    "volumechange",
  ]) {
    session.media.addEventListener(
      type,
      () => element.dispatchEvent(new Event(type)),
      { signal: events.signal },
    );
  }
  session.media.muted = element.muted;
  session.media.volume = element.volume;
  return {
    media: session.media,
    destroy() {
      events.abort();
      session.destroy();
    },
  };
}
// Limit each upcoming audio file independently and keep it in memory only.
const MAX_PRELOAD_BYTES = 32 * 1024 * 1024;
async function preloadFile(result: PlaybackPreparation, signal: AbortSignal) {
  const response = await fetch(relayUrl(result), {
    signal,
    headers: { "X-Crate-Digger-Web": "1" },
  });
  if (!response.ok || !response.body) return;
  const length = Number(response.headers.get("Content-Length"));
  if (length > MAX_PRELOAD_BYTES) {
    await response.body.cancel();
    return;
  }
  const reader = response.body.getReader();
  const chunks: Uint8Array<ArrayBuffer>[] = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_PRELOAD_BYTES) {
        await reader.cancel();
        return;
      }
      chunks.push(value);
    }
    if (!signal.aborted && size > 0 && (!length || length === size))
      return {
        blob: new Blob(chunks, {
          type: response.headers.get("Content-Type") || "audio/mpeg",
        }),
      };
  } finally {
    reader.releaseLock();
  }
}

import { useEffect, useRef, type RefObject } from "react";
import { cacheHeaders, deviceCache } from "./playback-cache";
import { api } from "@/lib/api";
import type { Link, Track } from "@/lib/types";
import { canPlay } from "@/lib/providers";
import {
  engineFor,
  type PlaybackPreparation,
  type EngineSession,
  type WarmMedia,
} from "./playback-engine";

function validTarget(result: PlaybackPreparation, id: number) {
  if (result.format === "managed")
    return (
      result.track_id === id &&
      result.url === undefined &&
      typeof result.media_id === "string" &&
      /^[A-Za-z0-9_.-]{1,256}$/.test(result.media_id)
    );
  const expected = `/api/tracks/${id}/playback`;
  const pinned = `${expected}?provider=${encodeURIComponent(result.provider || "")}`;
  return result.url === expected || result.url === pinned;
}

export function describePlayback(
  result: PlaybackPreparation,
  sources: Link[],
  id: number,
) {
  const selected = result.provider
    ? sources.find((link) => link.provider === result.provider)
    : sources[0];
  if (
    !selected ||
    !validTarget(result, id) ||
    (result.mode && !["full", "preview"].includes(result.mode)) ||
    !engineFor(result)
  )
    throw new Error("Invalid playback response.");
  return {
    provider: selected.provider,
    label: result.label || selected.label || selected.provider,
    mode: result.mode || selected.playback_mode || "full",
    uploader: result.attribution?.uploader,
    uploaderUrl: result.attribution?.uploader_url,
  };
}

export interface PreloadedPlayback {
  id: number;
  key: string;
  result?: PlaybackPreparation;
  warm?: WarmMedia;
  controller: AbortController;
  ready?: Promise<void>;
}
export function discardPlayback(
  entries: Map<number, PreloadedPlayback>,
  id: number,
) {
  entries.get(id)?.controller.abort();
  entries.delete(id);
}

export function providerKey(track?: Track | null) {
  return (
    track?.links
      ?.filter(canPlay)
      .map((link) =>
        JSON.stringify([link.provider, link.url, link.playback_mode]),
      )
      .join(",") || ""
  );
}

async function prepare(url: string, signal: AbortSignal) {
  const headers = cacheHeaders();
  const result = await api<PlaybackPreparation>(url, {
    method: "POST",
    signal,
    headers,
  });
  if (
    headers &&
    result.format !== "managed" &&
    result.cache_key &&
    /^[0-9a-f]{64}$/.test(result.cache_key)
  ) {
    result.device = deviceCache(result.cache_key);
    const warm = await result.device.read();
    signal.throwIfAborted();
    return { result, warm };
  }
  return { result, warm: undefined };
}

async function preloadRecording(
  entry: PreloadedPlayback,
  track: Track,
  cache: Map<number, PreloadedPlayback>,
) {
  const {
    id,
    controller: { signal },
  } = entry;
  try {
    const { result, warm } = await prepare(
      `/api/tracks/${id}/playback`,
      signal,
    );
    describePlayback(result, track.links!.filter(canPlay), id);
    if (signal.aborted) return;
    entry.result = result;
    entry.warm = warm;
    // A skip can claim the preparation while the POST is pending.
    if (warm || cache.get(id) !== entry) return;
    entry.warm = await engineFor(result)!.preload?.(result, signal, entry);
  } catch {
    // A failed shared download must not leave a rejected replay behind.
    entry.warm = undefined;
  }
}

export function useNextPlayback(
  next: Track | undefined,
  following: Track | undefined,
  playing: boolean,
  session: RefObject<EngineSession | null>,
  id?: number,
  previous?: Track,
) {
  const cached = useRef(new Map<number, PreloadedPlayback>());
  useEffect(() => {
    const entries = cached.current;
    return () => {
      for (const entry of entries.values()) entry.controller.abort();
      entries.clear();
    };
  }, []);

  useEffect(() => {
    const entries = cached.current;
    const upcoming = [next, following];
    for (const entry of entries.values()) {
      // Keep the last play's bytes as well as the two upcoming selections.
      // Going backwards makes the track we just left the next preload.
      if (
        entry.id === id ||
        (entry.warm &&
          previous?.track_id === entry.id &&
          providerKey(previous) === entry.key) ||
        upcoming.some(
          (track) =>
            track?.track_id === entry.id && providerKey(track) === entry.key,
        )
      )
        continue;
      discardPlayback(entries, entry.id);
    }
    if (!playing) return;
    for (const track of upcoming) {
      if (!track || entries.has(track.track_id)) continue;
      const key = providerKey(track);
      if (!key) continue;
      const entry: PreloadedPlayback = {
        id: track.track_id,
        key,
        controller: new AbortController(),
      };
      entries.set(entry.id, entry);
      entry.ready = preloadRecording(entry, track, entries);
    }
  }, [next, following, playing, id, previous]);

  // Only the immediate successor may join the timeline, even if the second
  // download finishes first. Reuse its bytes when it moves into first place.
  const nextId = next?.track_id;
  const key = providerKey(next);
  useEffect(() => {
    session.current?.timeline?.queue();
  }, [nextId, key, session]);
  useEffect(() => {
    const timeline = session.current?.timeline;
    const entry = nextId && cached.current.get(nextId);
    if (!playing || !timeline || !entry || entry.key !== key) return;
    let active = true;
    void Promise.resolve(entry.ready).then(() => {
      if (
        !active ||
        !entry.result ||
        !entry.warm ||
        entry.controller.signal.aborted
      )
        return;
      const input = engineFor(entry.result)?.timeline?.(
        entry.result,
        entry.warm,
      );
      if (input) timeline.queue(entry, input);
    });
    return () => {
      active = false;
    };
  }, [nextId, key, playing, session]);
  return cached;
}

export async function prepareRecording(
  id: number,
  key: string,
  excluded: string[],
  entries: Map<number, PreloadedPlayback>,
  signal: AbortSignal,
) {
  const preload = entries.get(id);
  let result: PlaybackPreparation | undefined;
  let warm: WarmMedia | undefined;
  if (preload && !excluded.length && preload.key === key) {
    if (preload.warm && preload.result)
      return {
        result: preload.result,
        entry: preload,
        source: "preloaded" as const,
      };

    // Claim a pending preparation, but never hold a manual skip behind a
    // speculative full-file download. Its replacement gets its own lifetime.
    entries.delete(id);
    if (!preload.result) {
      signal.addEventListener("abort", () => preload.controller.abort(), {
        once: true,
      });
      await preload.ready;
      signal.throwIfAborted();
    } else preload.controller.abort();
    result = preload.result;
    warm = preload.warm;
  } else if (preload) discardPlayback(entries, id);

  const source = result ? ("prepared" as const) : ("cold" as const);
  if (!result) {
    const params = new URLSearchParams();
    if (excluded.length) params.set("exclude", excluded.join(","));
    ({ result, warm } = await prepare(
      `/api/tracks/${id}/playback${params.size ? `?${params}` : ""}`,
      signal,
    ));
  }
  const entry: PreloadedPlayback = {
    id,
    key,
    result,
    warm,
    controller: new AbortController(),
  };
  return { result, entry, source: warm ? ("cached" as const) : source };
}

// Keep only the last successful start in the browser's User Timing timeline.
// "play" fires while waiting for bytes. "playing" is the first ready-to-render event.
export class PlaybackTiming {
  private prepared: number;
  private opened: number;
  private source = "resume";

  constructor(private start: number) {
    this.prepared = this.opened = start;
  }

  resolved(source: "cold" | "prepared" | "preloaded" | "cached") {
    this.source = source;
    this.prepared = this.opened = performance.now();
  }

  attached() {
    this.opened = performance.now();
  }

  playing(provider: string) {
    const name = "crate-digger:playback-start";
    const end = performance.now();
    performance.clearMeasures?.(name);
    performance.measure?.(name, {
      start: this.start,
      end,
      detail: {
        provider,
        source: this.source,
        prepareMs: this.prepared - this.start,
        openMs: this.opened - this.prepared,
        bufferMs: end - this.opened,
      },
    });
  }
}

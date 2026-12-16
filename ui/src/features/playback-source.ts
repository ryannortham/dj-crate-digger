import { useEffect, useRef, type RefObject } from "react";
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
function providerKey(track?: Track) {
  return (
    track?.links
      ?.filter(canPlay)
      .map((link) => link.provider)
      .join(",") || ""
  );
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
    const result = await api<PlaybackPreparation>(
      `/api/tracks/${id}/playback`,
      {
        method: "POST",
        signal,
      },
    );
    describePlayback(result, track.links!.filter(canPlay), id);
    if (signal.aborted) return;
    entry.result = result;
    // A skip can claim the preparation while the POST is pending.
    if (cache.get(id) !== entry) return;
    entry.warm = await engineFor(result)!.preload?.(result, signal);
  } catch {
    // Speculative failures must not interrupt the current track.
  }
}

export function useNextPlayback(
  next: Track | undefined,
  following: Track | undefined,
  playing: boolean,
  session: RefObject<EngineSession | null>,
  id?: number,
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
      // Keep both pending and completed requests across pause and promotion.
      if (
        entry.id === id ||
        upcoming.some(
          (track) =>
            track?.track_id === entry.id && providerKey(track) === entry.key,
        )
      )
        continue;
      entry.controller.abort();
      entries.delete(entry.id);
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
  }, [next, following, playing, id]);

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
    void entry.ready?.then(() => {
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
  preload: PreloadedPlayback | undefined,
  signal: AbortSignal,
) {
  if (preload && !excluded.length && preload.id === id && preload.key === key) {
    const { controller } = preload;
    signal.addEventListener("abort", () => controller.abort(), { once: true });
    // Never hold a manual skip behind a speculative full-file download.
    if (!preload.result) await preload.ready;
    else if (!preload.warm) controller.abort();
    signal.throwIfAborted();
    if (preload.result) return { result: preload.result, warm: preload.warm };
  } else preload?.controller.abort();
  const params = new URLSearchParams();
  if (excluded.length) params.set("exclude", excluded.join(","));
  const result = await api<PlaybackPreparation>(
    `/api/tracks/${id}/playback${params.size ? `?${params}` : ""}`,
    { method: "POST", signal },
  );
  return { result, warm: undefined };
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

  resolved(source: "cold" | "prepared" | "preloaded") {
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

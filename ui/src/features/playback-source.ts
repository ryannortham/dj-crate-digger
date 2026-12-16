import { useEffect, useRef, type RefObject } from "react";
import { api } from "@/lib/api";
import type { Link, Track } from "@/lib/types";
import type { AudioTimeline } from "./audio-timeline";
import { preloadHls } from "./playback-preload";

export const canPlay = (link: Link) =>
  !!link.playback_mode ||
  (link.playback_mode === undefined && link.provider === "tidal");
interface PlaybackPreparation {
  url: string;
  provider?: string;
  label?: string;
  mode?: string;
  format?: "audio" | "hls";
  codec?: string;
  attribution?: { uploader?: string; uploader_url?: string };
}
export function describePlayback(
  result: PlaybackPreparation,
  sources: Link[],
  id: number,
) {
  const expected = `/api/tracks/${id}/playback`;
  const selected =
    sources.find((link) => link.provider === result.provider) || sources[0];
  const pinned = `${expected}?provider=${encodeURIComponent(result.provider || "")}`;
  if (
    (result.url !== expected && result.url !== pinned) ||
    (result.provider &&
      !sources.some((link) => link.provider === result.provider)) ||
    (result.mode && !["full", "preview"].includes(result.mode)) ||
    (result.format && !["audio", "hls"].includes(result.format))
  )
    throw new Error("Invalid playback response.");
  return {
    provider: result.provider || selected.provider,
    label: result.label || selected.label || selected.provider,
    mode: result.mode || selected.playback_mode || "full",
    uploader: result.attribution?.uploader,
    uploaderUrl: result.attribution?.uploader_url,
  };
}

// Keep at most one upcoming audio file in memory, never in persistent storage.
const MAX_PRELOAD_BYTES = 32 * 1024 * 1024;
export interface PreloadedPlayback {
  id: number;
  key: string;
  result?: PlaybackPreparation;
  blob?: Blob;
  controller: AbortController;
  ready?: Promise<void>;
}
export function useNextPlayback(
  next: Track | undefined,
  playing: boolean,
  timeline: RefObject<AudioTimeline<PreloadedPlayback> | null>,
  id?: number,
) {
  const cached = useRef<PreloadedPlayback | null>(null);
  useEffect(
    () => () => {
      cached.current?.controller.abort();
      cached.current = null;
    },
    [],
  );
  const key =
    next?.links
      ?.filter(canPlay)
      .map((link) => link.provider)
      .join(",") || "";
  const nextId = next?.track_id;
  useEffect(() => {
    const previous = cached.current;
    // A natural pause precedes ended. Leave its in-flight request available
    // until it is claimed by the new selection or its successor changes.
    if (previous) {
      if (
        previous.id === id ||
        (previous.id === nextId && previous.key === key)
      )
        return;
      previous.controller.abort();
      timeline.current?.queue();
      cached.current = null;
    }
    if (!playing || !nextId || !key) return;
    const controller = new AbortController();
    const entry: PreloadedPlayback = { id: nextId, key, controller };
    cached.current = entry;
    entry.ready = (async () => {
      try {
        const result = await api<PlaybackPreparation>(
          `/api/tracks/${nextId}/playback`,
          {
            method: "POST",
            signal: controller.signal,
          },
        );
        describePlayback(result, next.links!.filter(canPlay), nextId);
        if (controller.signal.aborted) return;
        entry.result = result;
        if (cached.current !== entry) return;
        if (result.format === "hls") {
          await preloadHls(result.url, controller.signal);
          return;
        }
        const response = await fetch(result.url, {
          signal: controller.signal,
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
          if (
            !controller.signal.aborted &&
            size > 0 &&
            (!length || length === size)
          )
            entry.blob = new Blob(chunks, {
              type: response.headers.get("Content-Type") || "audio/mpeg",
            });
          if (
            entry.blob &&
            result.codec === "mp4a.40.2" &&
            cached.current === entry
          )
            timeline.current?.queue(entry, entry.blob);
        } finally {
          reader.releaseLock();
        }
      } catch {
        // Speculative failures must not interrupt the current track.
      }
    })();
    // Provider identity controls invalidation; metadata refreshes need no new request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nextId, key, playing, id, timeline]);
  return cached;
}

export async function prepareRecording(
  id: number,
  key: string,
  excluded: string[],
  preload: PreloadedPlayback | null,
  signal: AbortSignal,
) {
  if (preload && !excluded.length && preload.id === id && preload.key === key) {
    const { controller } = preload;
    signal.addEventListener("abort", () => controller.abort(), { once: true });
    // Never hold a manual skip behind a speculative full-file download.
    if (!preload.result) await preload.ready;
    else if (!preload.blob) controller.abort();
    signal.throwIfAborted();
    if (preload.result) return { result: preload.result, blob: preload.blob };
  } else preload?.controller.abort();
  const params = new URLSearchParams();
  if (excluded.length) params.set("exclude", excluded.join(","));
  const result = await api<PlaybackPreparation>(
    `/api/tracks/${id}/playback${params.size ? `?${params}` : ""}`,
    { method: "POST", signal },
  );
  return { result, blob: undefined };
}

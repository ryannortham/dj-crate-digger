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
export function useNextPlayback(
  next: Track | undefined,
  playing: boolean,
  session: RefObject<EngineSession | null>,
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
      session.current?.timeline?.queue();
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
        const engine = engineFor(result)!;
        entry.warm = await engine.preload?.(result, controller.signal);
        if (
          !controller.signal.aborted &&
          cached.current === entry &&
          entry.warm
        ) {
          const input = engine.timeline?.(result, entry.warm);
          if (input) session.current?.timeline?.queue(entry, input);
        }
      } catch {
        // Speculative failures must not interrupt the current track.
      }
    })();
    // Provider identity controls invalidation; metadata refreshes need no new request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nextId, key, playing, id, session]);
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

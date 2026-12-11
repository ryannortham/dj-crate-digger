import { notifyRunnerComplete, waitForRunner } from "./runner-wait";
import { useCallback, useRef, useSyncExternalStore } from "react";
import { QueryObserver } from "@tanstack/react-query";
import { api, ApiError, json, queryClient } from "@/lib/api";
import { loadGenres } from "@/lib/genres";
import type { Run, Track } from "@/lib/types";

type GenreItem = Pick<Track, "track_id" | "primary_genre">;
const visible = new Map<Element, GenreItem>();
const checked = new Map<number, number>();
const pending = new Set<number>();
const listeners = new Set<() => void>();
let working = false;
let timer: ReturnType<typeof setTimeout> | undefined;

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useGenrePending(trackId: number) {
  return useSyncExternalStore(subscribe, () => pending.has(trackId));
}

function notify() {
  for (const listener of listeners) listener();
}

export function applyGenres(items: GenreItem[]) {
  const tags = new Map(
    items
      .filter((item) => item.primary_genre)
      .map((item) => [item.track_id, item.primary_genre]),
  );
  if (!tags.size) return;
  function patch(value: unknown): unknown {
    if (!value || typeof value !== "object") return value;
    if (Array.isArray(value)) {
      const next = value.map(patch);
      return next.some((item, index) => item !== value[index]) ? next : value;
    }
    const record = value as Record<string, unknown>;
    const entries = Object.entries(record).map(
      ([key, item]) => [key, patch(item)] as const,
    );
    const tag = tags.get(record.track_id as number);
    if (tag) entries.push(["primary_genre", tag]);
    return tag || entries.some(([key, item]) => item !== record[key])
      ? Object.fromEntries(entries)
      : value;
  }
  for (const key of [
    "library",
    "track",
    "people",
    "dig",
    "downloads",
    "search-history",
  ]) {
    queryClient.setQueriesData({ queryKey: [key] }, patch);
  }
  for (const id of tags.keys()) {
    void queryClient.invalidateQueries({
      queryKey: ["track", id],
      exact: true,
    });
  }
}

function pendingIds() {
  if (document.visibilityState !== "visible") return [];
  return [...new Set([...visible.values()].map((track) => track.track_id))]
    .filter((id) => Date.now() - (checked.get(id) ?? 0) >= 60_000)
    .slice(0, 50);
}

function schedule() {
  if (working || timer || !pendingIds().length) return;
  timer = setTimeout(() => {
    timer = undefined;
    void drain();
  }, 150);
}

async function drain() {
  working = true;
  let conflicts = 0;
  try {
    while (pendingIds().length) {
      const ids = pendingIds();
      for (const id of ids) pending.add(id);
      notify();
      try {
        let run = await api<Run>(
          "/api/runs",
          json("POST", {
            kind: "genres-enrich",
            params: { track_ids: ids, visible: true },
          }),
        );
        while (run.status === "running") {
          await new Promise((resolve) => setTimeout(resolve, 1000));
          run = await api<Run>(`/api/runs/${run.id}`);
        }
        conflicts = 0;
        notifyRunnerComplete();
        applyGenres(run.result?.items ?? []);
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          // Recheck visibility after waiting for the shared runner.
          await waitForRunner(conflicts++);
          continue;
        }
        // Optional metadata must leave the listening controls usable.
      } finally {
        for (const id of ids) pending.delete(id);
        notify();
      }
      for (const id of ids) checked.set(id, Date.now());
    }
  } finally {
    working = false;
  }
}

const observed = new Map<Element, number>();
let intersection: IntersectionObserver | undefined;
let unsubscribeCatalogue: (() => void) | undefined;

function observeCatalogue(available: boolean) {
  if (available === !!intersection) return;
  if (!available) {
    intersection?.disconnect();
    intersection = undefined;
    visible.clear();
    document.removeEventListener("visibilitychange", schedule);
    return;
  }
  intersection = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      const id = observed.get(entry.target);
      if (id != null && entry.isIntersecting && entry.intersectionRatio > 0) {
        visible.set(entry.target, { track_id: id });
        schedule();
      } else visible.delete(entry.target);
    }
  });
  for (const node of observed.keys()) intersection.observe(node);
  document.addEventListener("visibilitychange", schedule);
}

function watchGenre(node: Element, id: number) {
  observed.set(node, id);
  if (unsubscribeCatalogue) {
    intersection?.observe(node);
  } else {
    const catalogue = new QueryObserver(queryClient, {
      queryKey: ["genres"],
      queryFn: ({ signal }) => loadGenres(signal),
      select: (data) =>
        data.buckets.some(
          (bucket) => bucket.id > 0 && bucket.state === "active",
        ),
    });
    unsubscribeCatalogue = catalogue.subscribe(({ data }) =>
      observeCatalogue(data === true),
    );
    observeCatalogue(catalogue.getCurrentResult().data === true);
  }
  return () => {
    observed.delete(node);
    visible.delete(node);
    intersection?.unobserve(node);
    if (!observed.size) {
      unsubscribeCatalogue?.();
      unsubscribeCatalogue = undefined;
      observeCatalogue(false);
    }
  };
}

export function useVisibleGenre<T extends HTMLElement>(
  track?: GenreItem | null,
) {
  const id = track?.primary_genre ? undefined : track?.track_id;
  const stop = useRef<(() => void) | undefined>(undefined);
  return useCallback(
    (node: T | null) => {
      stop.current?.();
      stop.current =
        node && id != null && typeof IntersectionObserver !== "undefined"
          ? watchGenre(node, id)
          : undefined;
    },
    [id],
  );
}

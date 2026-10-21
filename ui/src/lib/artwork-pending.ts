import { useSyncExternalStore } from "react";

// Each queued track owns its cover and portraits; shared portraits can belong to several pages.
const requests = new Map<number, Set<string>>();
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
export const coverKey = (id: number) => `track:${id}`;
export const portraitKey = (id: number) => `person:${id}`;
export function beginArtwork(id: number, keys: string[]) {
  requests.set(id, new Set(keys));
  notify();
}
export function updateArtworkPending(
  ids: number[],
  pending: Set<string>,
  people: number[] = [],
) {
  const portraits = new Set(people.map(portraitKey));
  for (const [id, keys] of requests) {
    for (const key of keys) {
      if ((ids.includes(id) || portraits.has(key)) && !pending.has(key))
        keys.delete(key);
    }
  }
  notify();
}
export function finishArtwork(ids: number[]) {
  for (const id of ids) requests.delete(id);
  notify();
}
export function useArtworkPending(key?: string) {
  return useSyncExternalStore(
    subscribe,
    () => !!key && [...requests.values()].some((keys) => keys.has(key)),
    () => false,
  );
}

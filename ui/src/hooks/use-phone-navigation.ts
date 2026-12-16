import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { useScreenTransition } from "@/components/screen-transition";
import { mobileQuery } from "./use-mobile";

type PlayerPage = "player" | "details" | "queue" | "genre";
type PlayerEntry = {
  page: PlayerPage;
  parent?: PlayerPage;
  depth: number;
  genreTrack?: number;
};
type PageState = {
  from?: string;
  detailScroll?: number;
  player?: PlayerEntry;
  folder?: { path: string; back?: string };
  layers?: Record<string, string>;
  topLayer?: string;
};
export function pageState() {
  return history.state as PageState | null;
}
const changed = "phone-navigation";
function subscribe(listener: () => void) {
  window.addEventListener("popstate", listener);
  window.addEventListener(changed, listener);
  return () => {
    window.removeEventListener("popstate", listener);
    window.removeEventListener(changed, listener);
  };
}

// Entries inherit the underlying page and any parent layer. Browser Back,
// gesture dismissal and explicit close therefore restore the same state.
export function usePhoneLayer(key: string) {
  const value = useSyncExternalStore(
    subscribe,
    () => pageState()?.layers?.[key],
  );
  function set(next?: string) {
    const state = pageState();
    if (!next) {
      if (state?.topLayer === key) history.back();
      return;
    }
    const entry = {
      ...state,
      layers: { ...state?.layers, [key]: next },
      topLayer: key,
    };
    if (state?.topLayer === key) history.replaceState(entry, "");
    else history.pushState(entry, "");
    window.dispatchEvent(new Event(changed));
  }
  return [value, set] as const;
}

// History owns the destination. Stage external changes outside popstate so
// React can capture the old screen before committing the next one.
function useDestination<T>(target: T, scope?: "player") {
  const [screens, setScreens] = useState({ current: target, previous: target });
  const change = useCallback((next: T) => {
    setScreens(({ current }) => ({ current: next, previous: current }));
  }, []);
  const { current } = screens;
  const commit = useScreenTransition(current, change, scope);
  const animate = !scope || (!!current && !!target);
  if (!animate && target !== current) change(target);
  useEffect(() => {
    if (!animate || target === current) return;
    const frame = requestAnimationFrame(() => commit(target));
    return () => cancelAnimationFrame(frame);
  }, [target, current, commit, animate]);
  return screens;
}

export function useTransitionedPhoneLayer(key: string) {
  const [layer, setLayer] = usePhoneLayer(key);
  return [useDestination(layer).current, setLayer] as const;
}

export function closePlayerPage() {
  if (pageState()?.topLayer === "player") history.back();
}

export function openPlayerPage(page: PlayerPage, genreTrack?: number) {
  const state = pageState();
  const current = state?.player;
  if (current?.page === page) return;
  if (current?.parent === page) {
    closePlayerPage();
    return;
  }
  const player: PlayerEntry = {
    page,
    parent: current?.page,
    depth: (current?.depth ?? 0) + 1,
    genreTrack,
  };
  history.pushState(
    { ...state, player, topLayer: "player", detailScroll: 0 },
    "",
  );
  window.dispatchEvent(new Event(changed));
}

// replaceState clones the entire history entry, including when only the
// underlying page's scroll or filters changed. React needs a stable snapshot
// until the player destination itself changes.
let snapshot: PlayerEntry | undefined;
function playerSnapshot() {
  const next = pageState()?.player;
  if (
    next?.page !== snapshot?.page ||
    next?.parent !== snapshot?.parent ||
    next?.depth !== snapshot?.depth ||
    next?.genreTrack !== snapshot?.genreTrack
  )
    snapshot = next;
  return snapshot;
}

export function usePlayerNavigation() {
  const target = useSyncExternalStore(subscribe, playerSnapshot);
  // Only animate inside an open sheet. Retain the departing page while
  // Radix owns the opening and dismissal animations.
  const { current, previous } = useDestination(target, "player");
  const entry = current ?? previous;
  const page = entry?.page ?? "player";
  return {
    open: !!current,
    page,
    details:
      page === "details" || (page === "genre" && entry?.parent === "details"),
    genreTrack: entry?.genreTrack,
    back: !!current && !!previous && current.depth < previous.depth,
  };
}

export function pushTab(params: URLSearchParams) {
  const url = "?" + params.toString();
  if (window.matchMedia?.(mobileQuery).matches)
    history.pushState(
      {
        ...pageState(),
        layers: undefined,
        topLayer: undefined,
        player: undefined,
      },
      "",
      url,
    );
  else history.replaceState(history.state, "", url);
}

export function useTabBack(
  view: string,
  initial: string,
  change: (value: string) => void,
) {
  useEffect(() => {
    function restore() {
      const params = new URLSearchParams(location.search);
      if (params.get("view") === view)
        change(params.get("tab") === "history" ? "history" : initial);
    }
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, [view, initial, change]);
}

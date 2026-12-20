import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useState,
  useSyncExternalStore,
} from "react";
import {
  useScreenTransition,
  type PlayerDirection,
} from "@/components/screen-transition";
import { playerPull } from "./player-pull";
import { mobileQuery } from "./use-mobile";

type PlayerPage = "player" | "details" | "queue" | "genre";
type PlayerEntry = {
  page: PlayerPage;
  parent?: PlayerPage;
  detailTrack?: number | "playing";
  genreTrack?: number;
};
type PageState = {
  from?: string;
  personOrigin?: boolean;
  backStack?: { url: string; state: PageState }[];
  playerScroll?: number;
  queueScrollTrack?: number;
  player?: PlayerEntry;
  folder?: { path: string; back?: string };
  layers?: Record<string, string>;
  topLayer?: string;
};
export function pageState() {
  return history.state as PageState | null;
}
export const installedTouchQuery =
  "(display-mode: standalone) and (pointer: coarse)";

// Chrome refuses window.close() once pushState has added even a forward
// entry. For a fresh installed window, keep its page stack in the current
// history entry so it survives reloads and Yes can still close the window.
export function pushPage(next: PageState, url?: string) {
  if (
    history.length !== 1 ||
    !window.navigation ||
    !("CloseWatcher" in window) ||
    !window.matchMedia?.(installedTouchQuery).matches
  ) {
    history.pushState(next, "", url);
    return;
  }
  const { backStack = [], ...state } = pageState() ?? {};
  // Match Chromium's 50-entry history bound without nesting older stacks.
  const previous = { url: location.href, state };
  history.replaceState(
    { ...next, backStack: [...backStack.slice(-48), previous] },
    "",
    url,
  );
}

export function popInstalledPage() {
  const stack = pageState()?.backStack;
  const previous = stack?.at(-1);
  if (!stack || !previous) return false;
  history.replaceState(
    { ...previous.state, backStack: stack.slice(0, -1) },
    "",
    previous.url,
  );
  window.dispatchEvent(new PopStateEvent("popstate", { state: pageState() }));
  return true;
}

export function backPage() {
  if (!popInstalledPage()) history.back();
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
      if (state?.topLayer === key) backPage();
      return;
    }
    const entry = {
      ...state,
      layers: { ...state?.layers, [key]: next },
      topLayer: key,
    };
    if (state?.topLayer === key) history.replaceState(entry, "");
    else pushPage(entry);
    window.dispatchEvent(new Event(changed));
  }
  return [value, set] as const;
}

// History owns the destination. Stage external changes outside popstate so
// React can capture the old screen before committing the next one.
function useDestination<T>(
  target: T,
  motion: (
    from: T,
    to: T,
  ) => "player" | "forward" | "back" | "workspace" | "sheet",
) {
  const [screens, setScreens] = useState({ current: target, previous: target });
  const change = useCallback((next: T) => {
    setScreens(({ current }) => ({ current: next, previous: current }));
  }, []);
  const { current } = screens;
  const scope = motion(current, target);
  const commit = useScreenTransition(current, change);
  if (scope === "sheet" && target !== current) change(target);
  useEffect(() => {
    if (scope === "sheet" || target === current) return;
    const frame = requestAnimationFrame(() => commit(target, scope));
    return () => cancelAnimationFrame(frame);
  }, [target, current, commit, scope]);
  return screens;
}

export function useTransitionedPhoneLayer(key: string) {
  const [layer, setLayer] = usePhoneLayer(key);
  const { current } = useDestination(layer, (_, to) =>
    to ? "forward" : "back",
  );
  return [current, setLayer] as const;
}

export function closePlayerPage() {
  if (pageState()?.topLayer === "player") backPage();
}

// Choosing the current tab is a destination of its own. Preserve its URL
// (including the selected sub-tab) and let Back restore the listening page.
export function openCurrentTab() {
  pushTab(new URLSearchParams(location.search));
  window.dispatchEvent(new Event(changed));
}

// A desktop row selection updates the open inspector in place. Retain that
// selection if the layout changes back to a phone before the next navigation.
export function replaceDetailTrack(trackId: number) {
  const state = pageState();
  if (state?.player?.page !== "details") return;
  history.replaceState(
    {
      ...state,
      player: { ...state.player, detailTrack: trackId },
      playerScroll: 0,
    },
    "",
  );
  window.dispatchEvent(new Event(changed));
}

export function openPlayerPage(page: PlayerPage, trackId?: number) {
  const state = pageState();
  const current = state?.player;
  if (current?.page === page) return;
  if (
    current?.parent === page &&
    (page !== "details" || current.detailTrack === trackId)
  ) {
    closePlayerPage();
    return;
  }
  const player: PlayerEntry = {
    page,
    parent: current?.page,
    // Only details opened from Now Playing follow the transport. A card's
    // chevron keeps its recording even when playback moves on.
    detailTrack:
      page === "details"
        ? current?.page === "player"
          ? "playing"
          : trackId
        : current?.detailTrack,
    genreTrack: page === "genre" ? trackId : undefined,
  };
  pushPage({ ...state, player, topLayer: "player", playerScroll: 0 });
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
    next?.detailTrack !== snapshot?.detailTrack ||
    next?.genreTrack !== snapshot?.genreTrack
  )
    snapshot = next;
  return snapshot;
}

type Preview = {
  from: PlayerEntry;
  to: PlayerEntry;
  pull: ReturnType<typeof playerPull>;
};

function usePlayerScreens() {
  const target = useSyncExternalStore(subscribe, playerSnapshot);
  // The preview changes only the rendered page. History and the selected
  // library row change once, when the gesture is accepted.
  const [preview, setPreview] = useState<Preview>();
  const stage = useScreenTransition(preview, setPreview);
  const screens = useDestination(target, (from, to) => {
    if (preview) return "sheet";
    if (from && to) return "player";
    if (to?.page === "details") return "forward";
    if (from?.page === "details") return "back";
    // Radix handles opening and dismissing the immersive player over a tab.
    return (from ?? to)?.page === "player" ? "sheet" : "workspace";
  });
  if (preview && preview.from !== target) setPreview(undefined);
  useLayoutEffect(() => {
    if (!preview) return;
    const transition = document.activeViewTransition;
    if (transition) return preview.pull.capture(transition);
    setPreview(undefined);
  }, [preview]);

  function beginPull() {
    if (
      !target ||
      preview ||
      document.activeViewTransition ||
      !("activeViewTransition" in document)
    )
      return;
    const to: PlayerEntry =
      target.page === "player"
        ? { page: "details", detailTrack: "playing", parent: "player" }
        : { page: "player", parent: "details" };
    const pull = playerPull(() =>
      setPreview((p) => (p?.pull === pull ? undefined : p)),
    );
    stage({ from: target, to, pull }, "pull");
    return pull;
  }
  const current = preview?.to ?? screens.current;
  const previous = preview?.from ?? screens.previous;
  return {
    current,
    previous,
    beginPull,
    expanding: preview?.from.page === "details",
  };
}

export function usePlayerNavigation() {
  const { current, previous, beginPull, expanding } = usePlayerScreens();
  const { page, parent } = current ?? {};
  const destination = page === "genre" ? parent : page;
  const back = !!page && previous?.parent === page;
  function direction(): PlayerDirection {
    if (page === "genre") return "up";
    if (previous?.page === "genre") return "down";
    if (page === "details" && previous?.page === "player") return "up";
    if (page === "player" && previous?.page === "details") return "down";
    return back ? "back" : "forward";
  }
  return {
    direction: direction(),
    expanding,
    beginPull,
    page,
    parent,
    from: previous?.page,
    destination:
      destination === "queue" || destination === "details"
        ? destination
        : undefined,
    modal: page === "player" || page === "genre",
    detailTrack: destination === "details" ? current?.detailTrack : undefined,
    genreTrack: current?.genreTrack,
    back,
  };
}

export function pushTab(params: URLSearchParams) {
  const url = "?" + params.toString();
  if (window.matchMedia?.(mobileQuery).matches)
    pushPage(
      {
        ...pageState(),
        layers: undefined,
        topLayer: undefined,
        player: undefined,
      },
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

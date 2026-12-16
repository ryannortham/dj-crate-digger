import { useEffect, useSyncExternalStore } from "react";
import { mobileQuery } from "./use-mobile";

type PageState = {
  from?: string;
  detailScroll?: number;
  previousTrackPage?: string;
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
    // Player and recording pages are destinations. Reusing the preceding
    // page avoids stacking duplicate entries when switching back and forth.
    const trackPage = key === "track";
    if (
      trackPage &&
      state?.topLayer === key &&
      state.previousTrackPage === next
    ) {
      history.back();
      return;
    }
    const entry = {
      ...state,
      layers: { ...state?.layers, [key]: next },
      topLayer: key,
      ...(trackPage
        ? { detailScroll: 0, previousTrackPage: state?.layers?.track }
        : {}),
    };
    if (!trackPage && state?.topLayer === key) history.replaceState(entry, "");
    else history.pushState(entry, "");
    window.dispatchEvent(new Event(changed));
  }
  return [value, set] as const;
}

export function pushTab(params: URLSearchParams) {
  const url = "?" + params.toString();
  if (window.matchMedia?.(mobileQuery).matches)
    history.pushState(
      { ...pageState(), layers: undefined, topLayer: undefined },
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

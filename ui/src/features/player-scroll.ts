import type { usePlayerNavigation } from "@/hooks/use-phone-navigation";

type BeginPull = ReturnType<typeof usePlayerNavigation>["beginPull"];

// Insert the Now Playing snap area above the list for this touch only.
// Wheel, focus, history restoration and track changes use list coordinates.
export function scrollToPlayer(
  view: HTMLElement,
  beginPull: BeginPull,
  expand: () => void,
) {
  const start = view.scrollTop;
  // A pull starting more than a screen down should only scroll the list.
  if (start >= view.clientHeight) return;
  const controller = new AbortController();
  const { signal } = controller;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let preview: ReturnType<BeginPull>;
  let touching = true;

  // Keep the snap point fixed when the incoming player changes the available
  // height. Landscape uses a shorter pull, just like the player transition.
  const boundary = Math.round(view.clientHeight * 0.8);
  view.style.setProperty("--player-snap", boundary + "px");
  view.setAttribute("data-player-scroll", "");
  view.scrollTop = boundary + start;

  function finish(commit: boolean) {
    signal.removeEventListener("abort", cancel);
    controller.abort();
    const top = Math.max(0, view.scrollTop - boundary);
    view.removeAttribute("data-player-scroll");
    view.style.removeProperty("--player-snap");
    view.scrollTop = top;
    preview?.release(commit);
    if (commit && view.isConnected) expand();
  }

  function scroll() {
    const pull = Math.max(0, boundary - view.scrollTop);
    if (pull && !reduced) preview ??= beginPull("scroll");
    preview?.seek(pull / boundary);
  }

  view.addEventListener("scroll", scroll, { signal });
  view.addEventListener(
    "scrollend",
    () => {
      // Setting the initial position can itself dispatch scrollend.
      if (!touching) finish(view.scrollTop <= 1);
    },
    { signal },
  );
  view.addEventListener(
    "touchend",
    () => {
      touching = false;
      // Taps and horizontal gestures have no pending scrollend.
      if (Math.abs(view.scrollTop - boundary - start) < 1) finish(false);
    },
    { signal },
  );
  const cancel = () => finish(false);
  signal.addEventListener("abort", cancel);
  view.addEventListener("touchcancel", cancel, { signal });
  window.addEventListener("blur", cancel, { signal });
  window.addEventListener("popstate", cancel, { signal });
  window.addEventListener("resize", cancel, { signal });
  return controller;
}

import type { TouchEvent as ReactTouchEvent } from "react";
import { trackPull } from "@/hooks/pull-motion";
import type { usePlayerNavigation } from "@/hooks/use-phone-navigation";

type BeginPull = ReturnType<typeof usePlayerNavigation>["beginPull"];

// Give the list room to keep scrolling past the top for this touch. The
// pinned content stays in place while the player transition follows the pull.
export function scrollToPlayer(
  view: HTMLElement,
  event: ReactTouchEvent<HTMLElement>,
  beginPull: BeginPull,
  expand: () => void,
) {
  const start = view.scrollTop;
  if (start >= window.innerHeight) return;
  const controller = new AbortController();
  const { signal } = controller;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const { clientX: x, clientY: y } = event.touches[0];
  const motion = trackPull(event.timeStamp);
  let preview: ReturnType<BeginPull>;
  let touching = true;

  const boundary = view.clientHeight;
  view.style.setProperty("--player-pull-space", boundary + "px");
  view.setAttribute("data-player-scroll", "");
  view.scrollTop = boundary + start;

  function finish(commit: boolean, velocity = 0) {
    signal.removeEventListener("abort", cancel);
    controller.abort();
    const top = Math.max(0, view.scrollTop - boundary);
    view.removeAttribute("data-player-scroll");
    view.style.removeProperty("--player-pull-space");
    view.scrollTop = top;
    preview?.release(commit, velocity);
    if (commit && view.isConnected) expand();
  }

  function scroll() {
    const pull = Math.max(0, boundary - view.scrollTop);
    // A fling through the list may reach the top after release. Only an
    // actual finger drag past the top can change screens.
    if (!touching) {
      if (pull) finish(false);
      return;
    }
    if (pull && !reduced) preview ??= beginPull("scroll");
    preview?.move(pull);
  }

  view.addEventListener("scroll", scroll, { signal });
  view.addEventListener(
    "scrollend",
    () => {
      if (!touching) finish(false);
    },
    { signal },
  );
  view.addEventListener(
    "touchmove",
    (move) => {
      if (move.touches.length !== 1) return cancel();
      motion.move(
        Math.max(0, move.touches[0].clientY - y - start),
        move.timeStamp,
      );
    },
    { passive: true, signal },
  );
  view.addEventListener(
    "touchend",
    (end) => {
      touching = false;
      const touch = end.changedTouches[0];
      const dy = touch.clientY - y;
      const { commit, velocity } = motion.release(
        Math.max(0, dy - start),
        end.timeStamp,
      );
      if (view.scrollTop <= boundary || preview) {
        finish(
          commit &&
            dy > Math.abs(touch.clientX - x) &&
            view.scrollTop <= boundary,
          velocity,
        );
      } else if (Math.abs(view.scrollTop - boundary - start) < 1) {
        // Taps have no pending scrollend.
        finish(false);
      }
    },
    { passive: true, signal },
  );
  const cancel = () => finish(false);
  signal.addEventListener("abort", cancel);
  view.addEventListener("touchcancel", cancel, { signal });
  window.addEventListener("blur", cancel, { signal });
  window.addEventListener("popstate", cancel, { signal });
  window.addEventListener("resize", cancel, { signal });
  return controller;
}

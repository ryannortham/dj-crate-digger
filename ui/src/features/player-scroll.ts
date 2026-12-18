import type { TouchEvent as ReactTouchEvent } from "react";
import { trackPull } from "@/hooks/pull-motion";
import type { usePlayerNavigation } from "@/hooks/use-phone-navigation";

type BeginPull = ReturnType<typeof usePlayerNavigation>["beginPull"];

// Observe the finger without intercepting native scrolling. Only the part
// of the drag beyond the list's top belongs to the player.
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

  const cancel = () => controller.abort();
  signal.addEventListener("abort", () => preview?.release(false));
  view.addEventListener("touchcancel", cancel, { signal });
  window.addEventListener("blur", cancel, { signal });
  window.addEventListener("popstate", cancel, { signal });
  window.addEventListener("resize", cancel, { signal });

  let pull = 0;
  let vertical = false;
  function distance(touch: Touch) {
    const dy = touch.clientY - y;
    // Once a downward pull starts, sideways drift cannot rewind it.
    if (!vertical && dy >= 8 && dy > Math.abs(touch.clientX - x))
      vertical = true;
    return vertical ? Math.max(0, dy - start) : 0;
  }
  // The compositor may report reaching the top just after touchmove.
  // Stop observing on lift-off so momentum can never trigger a pull.
  function follow() {
    if (!reduced && pull && view.scrollTop <= 0) preview ??= beginPull();
    preview?.move(pull);
  }
  view.addEventListener("scroll", follow, { signal });

  view.addEventListener(
    "touchmove",
    (move) => {
      if (move.touches.length !== 1) return cancel();
      pull = distance(move.touches[0]);
      motion.move(pull, move.timeStamp);
      follow();
    },
    { passive: true, signal },
  );
  view.addEventListener(
    "touchend",
    (end) => {
      const touch = end.changedTouches[0];
      const { commit, velocity } = motion.release(
        distance(touch),
        end.timeStamp,
      );
      const expandPlayer = commit && view.scrollTop <= 0;
      preview?.release(expandPlayer, velocity);
      preview = undefined;
      controller.abort();
      if (expandPlayer && view.isConnected) expand();
    },
    { passive: true, signal },
  );
  return controller;
}

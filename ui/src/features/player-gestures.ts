import { useRef, type WheelEvent } from "react";
import { useSwipe } from "@/hooks/use-swipe";
import { useTrackSteps } from "@/hooks/use-track-steps";

function boundary(view: HTMLElement, details: boolean) {
  return details
    ? view.scrollTop <= 0
    : view.scrollTop + view.clientHeight >= view.scrollHeight - 1;
}

export function usePlayerGestures(
  trackId: number | undefined,
  details: boolean,
  vertical?: () => void,
) {
  const { previous, next } = useTrackSteps();
  const wheel = useRef({ at: -Infinity, amount: 0, eligible: false });
  const onTouchStart = useSwipe((view, target) => {
    if (
      !trackId ||
      target.closest("input, textarea, [role=slider], .playback-slider")
    )
      return;
    const horizontal = !details && !target.closest("a, button");
    const pull = boundary(view, details) ? vertical : undefined;
    if (!horizontal && !pull) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    return {
      directions: {
        left: horizontal ? next : undefined,
        right: horizontal ? previous : undefined,
        down: details ? pull : undefined,
        up: details ? undefined : pull,
      },
      drag(axis, distance) {
        if (reduced) return;
        view.setAttribute("data-dragging", "");
        if (axis === "horizontal") {
          view.style.setProperty("--cover-drag", distance + "px");
        } else {
          const progress = Math.min(
            1,
            Math.max(0, (details ? distance : -distance) / view.clientHeight),
          );
          view.style.setProperty(
            "--cover-pull",
            progress * (details ? 100 : -100) + "px",
          );
          view.style.setProperty(
            "--cover-scale",
            String(1 + progress * (details ? 1.2 : -0.6)),
          );
        }
      },
      reset() {
        view.removeAttribute("data-dragging");
        view.style.removeProperty("--cover-drag");
        view.style.removeProperty("--cover-pull");
        view.style.removeProperty("--cover-scale");
      },
    };
  }, trackId);

  function onWheel(event: WheelEvent<HTMLElement>) {
    const state = wheel.current;
    // Momentum from reaching the boundary cannot become a second gesture.
    if (event.timeStamp - state.at > 180) {
      state.amount = 0;
      state.eligible = boundary(event.currentTarget, details);
    }
    state.at = event.timeStamp;
    const amount = event.deltaY * (details ? -1 : 1);
    if (
      !vertical ||
      event.ctrlKey ||
      amount <= 0 ||
      Math.abs(event.deltaX) > amount
    ) {
      state.eligible = false;
      return;
    }
    if (!state.eligible) return;
    state.amount += amount * (event.deltaMode === 0 ? 1 : 16);
    if (state.amount >= 60) {
      state.eligible = false;
      vertical();
    }
  }
  return { onTouchStart, onWheel };
}

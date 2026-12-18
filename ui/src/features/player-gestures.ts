import { useEffect, useRef, type WheelEvent } from "react";
import type { usePlayerNavigation } from "@/hooks/use-phone-navigation";
import { scrollToPlayer } from "./player-scroll";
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
  beginPull: ReturnType<typeof usePlayerNavigation>["beginPull"],
  vertical?: () => void,
) {
  const { previous, next } = useTrackSteps();
  const wheel = useRef({ at: -Infinity, amount: 0, eligible: false });
  const scroll = useRef<AbortController | undefined>(undefined);
  useEffect(() => () => scroll.current?.abort(), [trackId]);
  const onTouchStart = useSwipe((view, target) => {
    scroll.current?.abort();
    if (
      !trackId ||
      target.closest("input, textarea, [role=slider], .playback-slider")
    )
      return;
    const horizontal = !details && !target.closest("a, button");
    const handle = target.closest(".inspector-bar, .detail-dock");
    if (
      details &&
      vertical &&
      !handle &&
      "onscrollend" in view &&
      CSS.supports("animation-timeline: scroll()")
    ) {
      scroll.current = scrollToPlayer(view, beginPull, vertical);
      return;
    }
    const pull = handle || boundary(view, details) ? vertical : undefined;
    if (!horizontal && !pull) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const fadeDistance = view.clientWidth / 2;
    let preview: ReturnType<typeof beginPull>;
    const accept =
      pull &&
      (() => {
        preview?.release(true);
        preview = undefined;
        pull();
      });
    return {
      threshold: view.matches(".inspector-bar") ? 72 : undefined,
      directions: {
        left: horizontal ? next : undefined,
        right: horizontal ? previous : undefined,
        down: details ? accept : undefined,
        up: details ? undefined : accept,
      },
      drag(axis, distance) {
        if (reduced) return;
        if (axis === "horizontal") {
          if (!view.hasAttribute("data-dragging")) {
            // Release the previous slide's animated transform and opacity
            // before handing control back to the finger.
            view
              .querySelector("[data-player-transition]")
              ?.getAnimations({ subtree: true })
              .find((animation) => animation.id === "cover-in")
              ?.finish();
            view.setAttribute("data-dragging", "");
          }
          view.style.setProperty("--cover-drag", distance + "px");
          view.style.setProperty(
            "--track-drag-opacity",
            String(Math.max(0, 1 - Math.abs(distance) / fadeDistance)),
          );
        } else {
          preview ??= beginPull();
          preview?.move(details ? distance : -distance);
        }
      },
      reset() {
        preview?.release(false);
        view.removeAttribute("data-dragging");
        view.style.removeProperty("--cover-drag");
        view.style.removeProperty("--track-drag-opacity");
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

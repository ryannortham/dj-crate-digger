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

// Add the drag to both sleeves' current transforms. A cancelled swipe
// resumes the interrupted slide as the CSS drag offset returns to zero.
function holdSlide(view: HTMLElement) {
  const track = view.querySelector<HTMLElement>("[data-player-transition]");
  const title = track?.querySelector("#playing");
  const opacity = title ? Number(getComputedStyle(title).opacity) : 1;
  const slides: Animation[] = [];
  for (const animation of track?.getAnimations({ subtree: true }) ?? []) {
    const effect = animation.effect as KeyframeEffect;
    if (animation.id === "track-crossfade" && effect.target === title)
      animation.cancel();
    if (animation.id === "cover-in" || animation.id === "cover-out") {
      animation.pause();
      effect.composite = "add";
      slides.push(animation);
    }
  }
  view.setAttribute("data-dragging", "");
  return {
    move(distance: number, fadeDistance: number) {
      track?.style.setProperty("--cover-drag", distance + "px");
      track?.style.setProperty(
        "--track-drag-opacity",
        String(opacity * Math.max(0, 1 - Math.abs(distance) / fadeDistance)),
      );
    },
    release(velocity: number) {
      if (track) track.dataset.slideVelocity = String(velocity);
    },
    resume() {
      view.removeAttribute("data-dragging");
      if (track) delete track.dataset.slideVelocity;
      track?.style.removeProperty("--cover-drag");
      track?.style.removeProperty("--track-drag-opacity");
      for (const slide of slides)
        if (slide.playState === "paused") slide.play();
    },
  };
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
  const onTouchStart = useSwipe((view, target, event) => {
    scroll.current?.abort();
    if (
      !trackId ||
      target.closest("input, textarea, [role=slider], .playback-slider")
    )
      return;
    const horizontal = !details && !target.closest("a, button");
    const handle = target.closest(".inspector-bar, .detail-dock");
    if (details && vertical && !handle) {
      scroll.current = scrollToPlayer(view, event, beginPull, vertical);
      return;
    }
    const pull = handle || boundary(view, details) ? vertical : undefined;
    if (!horizontal && !pull) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const fadeDistance = view.clientWidth / 2;
    let preview: ReturnType<typeof beginPull>;
    let drag: ReturnType<typeof holdSlide> | undefined;
    const skip = (step?: () => void) =>
      horizontal && step
        ? (velocity: number) => {
            drag?.release(velocity);
            step();
          }
        : undefined;
    const accept =
      pull &&
      ((velocity: number) => {
        preview?.release(true, velocity);
        preview = undefined;
        pull();
      });
    return {
      directions: {
        left: skip(next),
        right: skip(previous),
        down: details ? accept : undefined,
        up: details ? undefined : accept,
      },
      drag(axis, distance) {
        if (reduced) return;
        if (axis === "horizontal") {
          drag ??= holdSlide(view);
          drag.move(distance, fadeDistance);
        } else {
          preview ??= beginPull();
          preview?.move(details ? distance : -distance);
        }
      },
      reset(velocity) {
        preview?.release(false, velocity);
        drag?.resume();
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

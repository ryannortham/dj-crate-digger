import { useEffect, useRef, type TouchEvent as ReactTouchEvent } from "react";
import { trackPull } from "./pull-motion";

type Axis = "horizontal" | "vertical";
type Direction = "left" | "right" | "up" | "down";
type Gesture = {
  // Decide which directions we can claim before native scrolling starts.
  directions: Partial<Record<Direction, (velocity: number) => void>>;
  threshold?: number;
  drag?: (axis: Axis, distance: number) => void;
  reset?: (velocity: number) => void;
};

function axisFor(x: number, y: number): Axis | undefined {
  if (Math.abs(x) > Math.abs(y) * 1.25) return "horizontal";
  if (Math.abs(y) > Math.abs(x) * 1.25) return "vertical";
}

// A diagonal drag is no longer a tap, but hasn't picked a direction yet.
export function touchIntent(dx: number, dy: number) {
  if (Math.max(Math.abs(dx), Math.abs(dy)) < 8) return "tap";
  return axisFor(dx, dy);
}

function direction(axis: Axis, distance: number): Direction {
  if (axis === "horizontal") return distance < 0 ? "left" : "right";
  return distance < 0 ? "up" : "down";
}

function canStartSlide(gesture: Gesture, dx: number, dy: number) {
  return (
    Math.abs(dx) >= 4 &&
    axisFor(dx, dy) === "horizontal" &&
    gesture.directions[direction("horizontal", dx)]
  );
}

// React delegates passive touchmove events. Bind a cancellable listener only
// for the duration of a candidate swipe, leaving ordinary scrolling native.
export function useSwipe(
  start: (
    view: HTMLElement,
    target: Element,
    event: ReactTouchEvent<HTMLElement>,
  ) => Gesture | undefined,
  resetKey?: number | string,
) {
  const clear = useRef<(() => void) | undefined>(undefined);
  useEffect(() => () => clear.current?.(), [resetKey]);

  return (event: ReactTouchEvent<HTMLElement>) => {
    clear.current?.();
    if (event.touches.length !== 1 || !(event.target instanceof Element))
      return;
    const view: HTMLElement = event.currentTarget;
    const { clientX: x, clientY: y } = event.touches[0];
    if (x < 20 || x > window.innerWidth - 20) return;
    const gesture = start(view, event.target, event);
    if (!gesture) return;
    const at = event.timeStamp;
    const pull = gesture.threshold === undefined ? trackPull(at) : undefined;
    const sign = gesture.directions.up ? -1 : 1;
    const slide =
      gesture.threshold === undefined &&
      (gesture.directions.left || gesture.directions.right)
        ? trackPull(at)
        : undefined;
    const controller = new AbortController();
    const { signal } = controller;
    let axis: Axis | undefined;
    // The source viewport can be detached while previewing a page.
    const width = view.clientWidth;
    const reset = (velocity = 0) => {
      controller.abort();
      gesture.reset?.(velocity);
      clear.current = undefined;
    };
    const cancel = () => reset();
    clear.current = cancel;
    window.addEventListener("blur", cancel, { signal });
    view.addEventListener("touchcancel", cancel, { signal });
    // Before the first touchmove, pointer events already report small drags.
    // Hand over to the cancellable listener as soon as touch moves arrive.
    const earlySlide = (move: PointerEvent) => {
      if (move.pointerType !== "touch" || !move.isPrimary) return;
      const dx = move.clientX - x;
      if (!axis && !canStartSlide(gesture, dx, move.clientY - y)) return;
      axis = "horizontal";
      slide?.move(dx, move.timeStamp);
      gesture.drag?.(axis, dx);
    };
    if (slide && event.target.closest(".playing-art"))
      view.addEventListener("pointermove", earlySlide, { signal });
    view.addEventListener(
      "touchmove",
      (move) => {
        if (!move.cancelable || move.touches.length !== 1) return reset();
        view.removeEventListener("pointermove", earlySlide);
        const dx = move.touches[0].clientX - x;
        const dy = move.touches[0].clientY - y;
        if (axis !== "horizontal") pull?.move(sign * dy, move.timeStamp);
        if (!axis) {
          const intent = touchIntent(dx, dy);
          if (intent === "tap") return;
          axis = intent;
          // Keep an ambiguous start alive until the finger picks an axis.
          if (!axis && pull) {
            move.preventDefault();
            return;
          }
          if (
            !axis ||
            !gesture.directions[
              direction(axis, axis === "horizontal" ? dx : dy)
            ]
          )
            return reset();
        }
        move.preventDefault();
        if (axis === "horizontal") slide?.move(dx, move.timeStamp);
        gesture.drag?.(axis, axis === "horizontal" ? dx : dy);
      },
      { passive: false, signal },
    );
    view.addEventListener(
      "touchend",
      (end) => {
        if (!axis) return reset();
        end.preventDefault();
        const touch = end.changedTouches[0];
        const horizontal = axis === "horizontal";
        const delta = horizontal ? touch.clientX - x : touch.clientY - y;
        const action = gesture.directions[direction(axis, delta)];
        const release = horizontal
          ? slide?.releaseSlide(delta, end.timeStamp, width)
          : pull?.release(sign * delta, end.timeStamp);
        const commit =
          release?.commit ??
          (gesture.threshold !== undefined &&
            Math.abs(delta) >= gesture.threshold);
        if (!action || !commit) return reset(release?.velocity);
        // Keep the release position until the destination captures the old frame.
        controller.abort();
        action(release?.velocity ?? 0);
      },
      { passive: false, signal },
    );
  };
}

export function useSwipeDismiss(
  dismiss: () => void,
  enabled: (target: Element) => boolean = () => true,
  direction: "right" | "down" = "down",
) {
  return useSwipe((_, target) =>
    enabled(target)
      ? {
          directions: { [direction]: dismiss },
          threshold: 72,
        }
      : undefined,
  );
}

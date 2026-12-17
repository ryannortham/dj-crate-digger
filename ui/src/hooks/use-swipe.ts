import { useEffect, useRef, type TouchEvent as ReactTouchEvent } from "react";

type Axis = "horizontal" | "vertical";
type Direction = "left" | "right" | "up" | "down";
type Gesture = {
  // Decide which directions we can claim before native scrolling starts.
  directions: Partial<Record<Direction, () => void>>;
  threshold?: number;
  drag?: (axis: Axis, distance: number) => void;
  reset?: () => void;
};

function axisFor(x: number, y: number): Axis | undefined {
  if (Math.abs(x) > Math.abs(y) * 1.25) return "horizontal";
  if (Math.abs(y) > Math.abs(x) * 1.25) return "vertical";
}

function direction(axis: Axis, distance: number): Direction {
  if (axis === "horizontal") return distance < 0 ? "left" : "right";
  return distance < 0 ? "up" : "down";
}

// React delegates passive touchmove events. Bind a cancellable listener only
// for the duration of a candidate swipe, leaving ordinary scrolling native.
export function useSwipe(
  start: (view: HTMLElement, target: Element) => Gesture | undefined,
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
    const gesture = start(view, event.target);
    if (!gesture) return;
    const at = event.timeStamp;
    const controller = new AbortController();
    const { signal } = controller;
    let axis: Axis | undefined;
    let threshold = 0;
    const reset = () => {
      controller.abort();
      gesture.reset?.();
      clear.current = undefined;
    };
    clear.current = reset;
    window.addEventListener("blur", reset, { signal });
    view.addEventListener("touchcancel", reset, { signal });
    view.addEventListener(
      "touchmove",
      (move) => {
        if (!move.cancelable || move.touches.length !== 1) return reset();
        const dx = move.touches[0].clientX - x;
        const dy = move.touches[0].clientY - y;
        if (!axis) {
          if (Math.max(Math.abs(dx), Math.abs(dy)) < 8) return;
          axis = axisFor(dx, dy);
          if (
            !axis ||
            !gesture.directions[
              direction(axis, axis === "horizontal" ? dx : dy)
            ]
          )
            return reset();
          // The source viewport can be detached while previewing a page.
          threshold =
            gesture.threshold ??
            Math.min(
              100,
              (axis === "horizontal" ? view.clientWidth : view.clientHeight) *
                0.2,
            );
        }
        move.preventDefault();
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
        const flick =
          !gesture.threshold &&
          Math.abs(delta) >= 26 &&
          Math.abs(delta) >= (end.timeStamp - at) * 0.5;
        if (!action || (Math.abs(delta) < threshold && !flick)) return reset();
        // Keep the release position until the destination captures the old frame.
        controller.abort();
        action();
      },
      { passive: false, signal },
    );
  };
}

export function useSwipeDismiss(
  dismiss: () => void,
  enabled: (target: Element) => boolean = () => true,
) {
  return useSwipe((_, target) =>
    enabled(target)
      ? {
          directions: { down: dismiss },
          threshold: 72,
        }
      : undefined,
  );
}

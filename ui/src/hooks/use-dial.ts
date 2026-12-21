import { useLayoutEffect, useRef, useState } from "react";
import { touchIntent } from "./use-swipe";

const holdMs = 220;
const doubleTapMs = 320;
const round = (value: number) =>
  Math.max(-1, Math.min(1, Math.round(value * 100) / 100));

function pointerIntent(x: number, y: number) {
  if (Math.max(Math.abs(x), Math.abs(y)) < 1) return "tap";
  return Math.abs(x) > Math.abs(y) ? "horizontal" : "vertical";
}

// One pixel per hundredth, with a small detent when crossing zero.
// Preserve the exact review-derived value if the drag returns to its start.
function dragValue(value: number, delta: number, fine: boolean) {
  if (!delta) return value;
  const target = round(value + delta / (fine ? 400 : 100));
  return !fine && Math.abs(value) > 0.03 && Math.abs(target) <= 0.03
    ? 0
    : target;
}

type Point = Pick<Touch, "clientX" | "clientY">;

// A quick vertical swipe belongs to the page. Holding first lets a thumb
// adjust vertically too. Once engaged, drift on the other axis is harmless.
export function useDial(
  value: number,
  disabled: boolean,
  save: (value: number) => void,
) {
  const [preview, setPreview] = useState<number | null>(null);
  const active = useRef<AbortController | null>(null);
  const tap = useRef<(Point & { time: number }) | null>(null);

  useLayoutEffect(
    () => () => {
      active.current?.abort();
      tap.current = null;
    },
    [disabled],
  );

  function commit(next: number) {
    if (next !== value) save(next);
  }

  function start(origin: Point, touch: boolean, fine = false) {
    const controller = new AbortController();
    active.current = controller;
    const { signal } = controller;
    const cancel = () => controller.abort();
    const previous = tap.current;
    tap.current = null;
    const time = performance.now();
    let axis: "horizontal" | "vertical" | undefined;
    let moved = false;
    let held = false;
    const hold = touch
      ? window.setTimeout(() => {
          held = true;
          setPreview(value);
        }, holdMs)
      : undefined;
    signal.addEventListener("abort", () => {
      window.clearTimeout(hold);
      active.current = null;
      setPreview(null);
    });
    window.addEventListener("blur", cancel, { signal });
    window.addEventListener("touchstart", cancel, { capture: true, signal });

    function update(point: Point, end: boolean) {
      const x = point.clientX - origin.clientX;
      const y = origin.clientY - point.clientY;
      if (!axis) {
        const intent = touch && !held ? touchIntent(x, y) : pointerIntent(x, y);
        if (intent !== "tap") {
          moved = true;
          window.clearTimeout(hold);
          if (touch && intent === "vertical" && !held) return cancel();
          axis = intent;
        }
      }
      if (axis) {
        const delta = axis === "horizontal" ? x : y;
        const next = dragValue(value, delta, fine);
        if (end) commit(next);
        else setPreview(next);
      } else if (
        end &&
        !moved &&
        !held &&
        performance.now() - time < doubleTapMs
      ) {
        if (
          previous &&
          time - previous.time < doubleTapMs &&
          Math.hypot(
            origin.clientX - previous.clientX,
            origin.clientY - previous.clientY,
          ) < 34
        ) {
          commit(0);
        } else {
          tap.current = {
            clientX: origin.clientX,
            clientY: origin.clientY,
            time: performance.now(),
          };
        }
      }
      if (end) cancel();
      return !!axis;
    }
    return { signal, cancel, update };
  }

  function onTouchStart(event: React.TouchEvent<HTMLElement>) {
    if (disabled || event.touches.length !== 1 || active.current) return;
    const dial = event.currentTarget;
    const first = event.touches[0];
    const { signal, cancel, update } = start(first, true);
    function follow(move: TouchEvent) {
      const end = move.type === "touchend";
      const point = end ? move.changedTouches[0] : move.touches[0];
      if (point.identifier !== first.identifier || (!end && !move.cancelable))
        return cancel();
      if (update(point, end) && move.cancelable) move.preventDefault();
    }
    dial.addEventListener("touchmove", follow, { passive: false, signal });
    dial.addEventListener("touchend", follow, { passive: false, signal });
    dial.addEventListener("touchcancel", cancel, { signal });
  }

  function onPointerDown(event: React.PointerEvent<HTMLElement>) {
    if (
      disabled ||
      event.pointerType === "touch" ||
      event.button !== 0 ||
      active.current
    )
      return;
    event.preventDefault();
    const dial = event.currentTarget;
    dial.focus({ preventScroll: true });
    dial.setPointerCapture(event.pointerId);
    const { signal, cancel, update } = start(event, false, event.shiftKey);
    function follow(move: PointerEvent) {
      if (move.pointerId === event.pointerId)
        update(move, move.type === "pointerup");
    }
    dial.addEventListener("pointermove", follow, { signal });
    dial.addEventListener("pointerup", follow, { signal });
    dial.addEventListener("pointercancel", cancel, { signal });
    dial.addEventListener("lostpointercapture", cancel, { signal });
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (disabled || active.current) return;
    const step = event.shiftKey ? 0.1 : 0.01;
    const keys: Record<string, number> = {
      ArrowRight: value + step,
      ArrowUp: value + step,
      ArrowLeft: value - step,
      ArrowDown: value - step,
      PageUp: value + 0.1,
      PageDown: value - 0.1,
      Home: -1,
      End: 1,
      Delete: 0,
      Backspace: 0,
    };
    if (Object.hasOwn(keys, event.key)) {
      event.preventDefault();
      commit(round(keys[event.key]));
    }
  }

  return { preview, onPointerDown, onTouchStart, onKeyDown };
}

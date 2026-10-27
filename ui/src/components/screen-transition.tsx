import {
  startTransition,
  useCallback,
  useEffect,
  useRef,
  ViewTransition,
  type ReactElement,
} from "react";
import { flushSync } from "react-dom";

export function useScreenTransition<T>(value: T, setValue: (next: T) => void) {
  const navigating = useRef(false);
  useEffect(() => {
    navigating.current = false;
  }, [value]);
  return useCallback(
    (next: T) => {
      // A second navigation takes over instead of waiting for the previous animation.
      if (navigating.current || document.activeViewTransition)
        flushSync(() => setValue(next));
      else if (matchMedia("(prefers-reduced-motion: reduce)").matches)
        setValue(next);
      else {
        navigating.current = true;
        startTransition(() => setValue(next));
      }
    },
    [setValue],
  );
}

// Wrap the workspace that stays the same size across routes, including its
// optional side panels. Capturing a resizing child scales the outgoing image.
export function ScreenTransition({ children }: { children: ReactElement }) {
  return (
    <ViewTransition name="workspace" default="none" update="screen-transition">
      {children}
    </ViewTransition>
  );
}

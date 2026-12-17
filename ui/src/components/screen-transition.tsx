import {
  addTransitionType,
  startTransition,
  useCallback,
  useEffect,
  useRef,
  ViewTransition,
  type ReactElement,
} from "react";
import { flushSync } from "react-dom";

export function useScreenTransition<T>(
  value: T,
  setValue: (next: T) => void,
  scope?: "player" | "pull",
) {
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
        startTransition(() => {
          if (scope) addTransitionType("player");
          if (scope === "pull") addTransitionType("pull");
          setValue(next);
        });
      }
    },
    [setValue, scope],
  );
}

// Wrap the workspace that stays the same size across routes, including its
// optional side panels. Capturing a resizing child scales the outgoing image.
export function ScreenTransition({
  children,
  playerDirection,
}: {
  children: ReactElement;
  playerDirection?: "forward" | "back" | "collapse" | "expand";
}) {
  return (
    <ViewTransition
      name={playerDirection ? "player" : "workspace"}
      default="none"
      update={
        playerDirection
          ? { default: "none", player: `player-${playerDirection}` }
          : { default: "screen-transition", player: "none" }
      }
    >
      {children}
    </ViewTransition>
  );
}

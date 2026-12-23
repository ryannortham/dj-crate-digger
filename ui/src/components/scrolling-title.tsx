import { useCallback } from "react";
import { milliseconds } from "@/components/card-entrance";
import { useMedia } from "@/hooks/use-media";
import "./scrolling-title.css";

const scrollId = "title-scroll";

export function restartScrollingTitles(root: HTMLElement) {
  for (const animation of root.getAnimations({ subtree: true })) {
    // Rewind the initial delay as well as the moving text.
    if (animation.id === scrollId) animation.currentTime = 0;
  }
}

// Loop only visible labels, keeping each tap target fixed.
function scrollTitle(label: HTMLSpanElement | null, waitForEntrance: boolean) {
  if (!label || typeof label.animate !== "function") return;
  const viewport = label.parentElement!;
  let pan: Animation | undefined;
  const cancel = () => {
    pan?.cancel();
    pan = undefined;
    delete label.dataset.repeat;
  };
  const start = () => {
    cancel();
    if (waitForEntrance && document.hidden) return;
    if (viewport.scrollWidth <= viewport.clientWidth) return;
    const style = getComputedStyle(label);
    const delay = waitForEntrance
      ? milliseconds(style, "--motion-title-hold")
      : 2 * milliseconds(style, "--motion-progress");
    if (!(delay > 0)) return;

    // The repeat starts exactly one label width (including the gap) away.
    label.dataset.repeat = label.textContent ?? "";
    pan = label.animate(
      { transform: ["translateX(0)", "translateX(-100%)"] },
      {
        delay,
        duration: label.offsetWidth * 32,
        iterations: Infinity,
        // Paint the first frame even when rewinding a running loop into its delay.
        fill: "backwards",
      },
    );
    pan.id = scrollId;
    if (!waitForEntrance) return;

    // An intersecting card can still be fading in behind a route snapshot.
    const entrance = viewport
      .closest("[data-media-card]")
      ?.getAnimations()
      .find((animation) => animation.id === "card-entrance");
    const transition = document.activeViewTransition;
    if (transition || entrance) {
      const pending = pan;
      pending.pause();
      void Promise.allSettled([transition?.finished, entrance?.finished]).then(
        () => {
          if (pan === pending) pending.play();
        },
      );
    }
  };
  const resize = new ResizeObserver(start);
  const stop = () => {
    resize.disconnect();
    document.removeEventListener("visibilitychange", start);
    cancel();
  };
  const visibility = new IntersectionObserver(
    ([entry]) => {
      if (entry.intersectionRatio >= 0.75) {
        resize.observe(viewport);
        if (waitForEntrance)
          document.addEventListener("visibilitychange", start);
      } else {
        stop();
      }
    },
    { threshold: 0.75 },
  );
  visibility.observe(viewport);
  return () => {
    visibility.disconnect();
    stop();
  };
}

export function ScrollingTitle({
  text,
  waitForEntrance = false,
}: {
  text: string;
  waitForEntrance?: boolean;
}) {
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  const ref = useCallback(
    (label: HTMLSpanElement | null) => scrollTitle(label, waitForEntrance),
    [waitForEntrance],
  );
  return (
    <span className="scrolling-title block truncate">
      <span key={text} ref={reduced ? undefined : ref}>
        {text}
      </span>
    </span>
  );
}

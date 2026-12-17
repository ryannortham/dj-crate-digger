import { flushSync } from "react-dom";

function sleeveBottom() {
  return document
    .querySelector("#sheet-detail .sleeve-face")
    ?.getBoundingClientRect().bottom;
}

// Drive React's existing player transition. The original touch stays attached
// to the outgoing viewport, even after the new page has been rendered.
export function playerPull(cancel: () => void) {
  const source = sleeveBottom();
  let progress = 0;
  let released: boolean | undefined;
  let animations: Animation[] = [];
  let frame = 0;
  let active: ViewTransition | undefined;
  let duration = 0;

  function seek(value: number) {
    progress = Math.max(0, Math.min(1, value));
    for (const animation of animations)
      animation.currentTime = progress * duration;
  }

  function release(commit: boolean) {
    released = commit;
    if (!active) return;
    const start = progress;
    const remaining = Number(commit) - start;
    const time = duration * Math.sqrt(Math.abs(remaining));
    const at = performance.now();
    function settle(now: number) {
      const t = time ? Math.min(1, Math.max(0, (now - at) / time)) : 1;
      seek(start + remaining * (1 - (1 - t) ** 3));
      if (t < 1) frame = requestAnimationFrame(settle);
      else active?.skipTransition();
    }
    frame = requestAnimationFrame(settle);
  }

  function capture(transition: ViewTransition) {
    // Align both pages to the actual bottom edge of the moving sleeve, even
    // on short screens, with long track titles, or in landscape.
    const target = sleeveBottom();
    const style = document.documentElement.style;
    if (source !== undefined && target !== undefined)
      style.setProperty("--player-travel", Math.abs(target - source) + "px");
    transition.ready.then(
      () => {
        active = transition;
        animations = document.getAnimations().filter((animation) => {
          const pseudo = (animation.effect as KeyframeEffect).pseudoElement;
          return (
            pseudo?.startsWith("::view-transition-") &&
            (pseudo.includes("(player") || pseudo.includes("(sleeve-"))
          );
        });
        duration = Number(
          animations[0]?.effect?.getComputedTiming().duration ?? 0,
        );
        for (const animation of animations) animation.pause();
        seek(progress);
        if (released !== undefined) release(released);
      },
      () => {}, // The browser can skip capture during an interrupted navigation.
    );
    void transition.finished.then(() => {
      cancelAnimationFrame(frame);
      active = undefined;
      animations = [];
      style.removeProperty("--player-travel");
      if (!released) {
        flushSync(cancel);
        // The scrub already restored the player. Finish the Radix sheet's
        // entrance before the library underneath can flash through.
        const sheet = document.querySelector(".now-playing-sheet");
        sheet?.getAnimations().forEach((animation) => animation.finish());
      }
    });
    return () => {
      if (released === undefined) transition.skipTransition();
    };
  }

  return { seek, release, capture };
}

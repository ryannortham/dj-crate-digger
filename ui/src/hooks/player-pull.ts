import { flushSync } from "react-dom";

function playerPositions() {
  // The opening sheet can still have its entrance offset during capture.
  let top =
    document
      .querySelector("#inspector #sheet-embed")
      ?.closest("[data-player-page]")
      ?.getBoundingClientRect().top ?? 0;
  // A scroll event can arrive before the pin animation catches up. Measure
  // from the pinned list position that the view transition will capture.
  const viewport = document.querySelector("#inspector [data-player-scroll]");
  const list = viewport?.querySelector(".player-scroll-content");
  if (viewport && list)
    top +=
      list.getBoundingClientRect().top - viewport.getBoundingClientRect().top;
  const centre = (selector: string) => {
    const rect = document
      .querySelector("#inspector #sheet-embed " + selector)
      ?.getBoundingClientRect();
    return rect && rect.top - top + rect.height / 2;
  };
  return {
    play: centre("[data-playback-toggle]"),
    reviews: centre(".review-actions"),
    controls: Array.from(
      document.querySelectorAll("#inspector #sheet-embed .transport button"),
      (button) => {
        const rect = button.getBoundingClientRect();
        return rect.left + rect.width / 2;
      },
    ),
  };
}

// Drive React's existing player transition. The original touch stays attached
// to the outgoing viewport, even after the new page has been rendered.
export function playerPull(cancel: () => void) {
  const source = playerPositions();
  let progress = 0;
  let drag: number | undefined;
  let travel = 0;
  let released: { commit: boolean; velocity: number } | undefined;
  let animations: Animation[] = [];
  let frame = 0;
  let active: ViewTransition | undefined;
  let duration = 0;

  function seek(value: number) {
    progress = Math.max(0, Math.min(1, value));
    for (const animation of animations)
      animation.currentTime = progress * duration;
  }

  function release(commit: boolean, velocity = 0) {
    released = { commit, velocity };
    if (!active) return;
    const start = progress;
    const remaining = Number(commit) - start;
    const speed = 1 + Math.min(1, Math.abs(velocity));
    const time = (duration * Math.sqrt(Math.abs(remaining))) / speed;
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
    // The header follows Play. The list follows the reviews, whose spacing
    // from Play changes when the seek bar moves below the controls.
    const target = playerPositions();
    const style = document.documentElement.style;
    if (source.play !== undefined && target.play !== undefined) {
      travel = Math.abs(target.play - source.play);
      style.setProperty("--player-travel", travel + "px");
    }
    // Complete the horizontal part first to clear space for the incoming title.
    const controls = ["previous", "toggle", "next"];
    controls.forEach((name, i) => {
      if (source.controls[i] !== undefined && target.controls[i] !== undefined)
        style.setProperty(
          "--player-" + name + "-shift",
          Math.abs(target.controls[i] - source.controls[i]) + "px",
        );
    });
    if (source.reviews !== undefined && target.reviews !== undefined)
      style.setProperty(
        "--review-travel",
        Math.abs(target.reviews - source.reviews) + "px",
      );
    transition.ready.then(
      () => {
        active = transition;
        animations = document.getAnimations().filter((animation) => {
          const pseudo = (animation.effect as KeyframeEffect).pseudoElement;
          return (
            pseudo?.startsWith("::view-transition-") &&
            pseudo.includes("(player")
          );
        });
        duration = Number(
          animations[0]?.effect?.getComputedTiming().duration ?? 0,
        );
        for (const animation of animations) animation.pause();
        if (drag === undefined) seek(progress);
        else move(drag);
        if (released) release(released.commit, released.velocity);
      },
      () => {}, // The browser can skip capture during an interrupted navigation.
    );
    void transition.finished.then(() => {
      cancelAnimationFrame(frame);
      active = undefined;
      animations = [];
      style.removeProperty("--player-travel");
      style.removeProperty("--review-travel");
      controls.forEach((name) =>
        style.removeProperty("--player-" + name + "-shift"),
      );
      if (!released?.commit) {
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

  function move(distance: number) {
    drag = distance;
    // In landscape the two play buttons can be very close.
    seek(distance / Math.max(travel, Math.min(window.innerHeight * 0.4, 360)));
  }
  return { move, release, capture };
}

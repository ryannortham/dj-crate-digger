import { flushSync } from "react-dom";

function playerPositions() {
  // The opening sheet can still have its entrance offset during capture.
  const top =
    document
      .querySelector("#inspector #sheet-embed")
      ?.closest("[data-player-page]")
      ?.getBoundingClientRect().top ?? 0;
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
    if (progress === Number(commit) || !duration) {
      active.skipTransition();
      return;
    }
    // Run the remaining animation on the browser timeline. The symmetric
    // curve gives both directions the same easing. Its inverse maps the
    // linear finger position to the same visual position on release.
    const time = 0.5 - Math.sin(Math.asin(1 - 2 * progress) / 3);
    const speed = 1 + Math.min(0.25, Math.abs(velocity) * 0.25);
    for (const animation of animations) {
      animation.effect?.updateTiming({
        easing: "cubic-bezier(0.333333, 0, 0.666667, 1)",
      });
      animation.currentTime = time * duration;
      animation.playbackRate = commit ? speed : -speed;
      animation.play();
    }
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
      active = undefined;
      animations = [];
      style.removeProperty("--player-travel");
      style.removeProperty("--review-travel");
      controls.forEach((name) =>
        style.removeProperty("--player-" + name + "-shift"),
      );
      if (!released?.commit) {
        flushSync(cancel);
        // The swipe already returned these elements to their final positions.
        // Replaying their entry animations can also shift the scroll anchor.
        const restored = document.querySelectorAll(
          '.now-playing-sheet, #sheet-detail .dock-row :is(.transport, .playback-progress, .dock-play), #sheet-detail [data-slot="accordion-content"]',
        );
        for (const element of restored)
          for (const animation of element.getAnimations()) animation.finish();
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

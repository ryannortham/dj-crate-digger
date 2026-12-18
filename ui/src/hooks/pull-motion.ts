const flickSpeed = 0.55;

// With control points at thirds of the duration, the initial slope is
// 3 * y1. Match the release speed in px/ms, then coast to a stop without
// overshooting, even if only a sliver of the next cover remains to travel.
export function flickEasing(
  velocity: number,
  remaining: number,
  duration: number,
) {
  if (velocity < flickSpeed || remaining <= 0 || !duration) return;
  const slope = Math.min(3, (velocity * duration) / remaining);
  return `cubic-bezier(0.333333, ${slope / 3}, 0.666667, 1)`;
}

// Vertical distances are positive towards the destination. Horizontal slides
// keep the signed offset until release, so reversing direction cancels a skip.
export function trackPull(start: number) {
  const samples = [{ at: start, distance: 0 }];
  let moves = 0;

  function move(distance: number, at: number) {
    // The first touchmove can repeat the last pointer sample.
    if (
      moves &&
      samples.at(-1)?.at === at &&
      samples.at(-1)?.distance === distance
    )
      return;
    moves++;
    samples.push({ at, distance });
    while (samples[0].at < at - 100) samples.shift();
  }

  function velocityAt(distance: number, at: number) {
    const first = samples.find((sample) => sample.at >= at - 100);
    let velocity = 0;
    if (first && first.at < at) {
      velocity = (distance - first.distance) / (at - first.at);
      // Chromium can coalesce a flick after a hold into one move followed
      // immediately by lift-off. Only count it if the finger didn't pause.
      if (moves === 1 && first.at !== start && at - first.at <= 32)
        velocity = distance / 32;
    }
    return velocity;
  }

  function release(distance: number, at: number) {
    const velocity = velocityAt(distance, at);
    // A deliberate flick back cancels even after crossing the distance threshold.
    const commit =
      velocity > -0.5 &&
      (distance >= 80 || (distance >= 26 && velocity >= 0.5));
    return { commit, velocity };
  }

  function releaseSlide(delta: number, at: number, width: number) {
    const distance = Math.abs(delta);
    const velocity = velocityAt(delta, at) * Math.sign(delta);
    const commit =
      velocity > -0.5 &&
      (distance >= Math.min(144, width * 0.3) ||
        (distance >= 40 && velocity >= flickSpeed));
    return { commit, velocity };
  }

  return { move, release, releaseSlide };
}

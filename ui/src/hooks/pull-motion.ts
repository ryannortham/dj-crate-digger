// Distances are positive towards the destination, in CSS pixels.
export function trackPull(start: number) {
  const samples = [{ at: start, distance: 0 }];
  let moves = 0;

  function move(distance: number, at: number) {
    moves++;
    samples.push({ at, distance });
    while (samples[0].at < at - 100) samples.shift();
  }

  function release(distance: number, at: number) {
    const first = samples.find((sample) => sample.at >= at - 100);
    let velocity = 0;
    if (first && first.at < at) {
      velocity = (distance - first.distance) / (at - first.at);
      // Chromium can coalesce a flick after a hold into one move followed
      // immediately by lift-off. Only count it if the finger didn't pause.
      if (moves === 1 && first.at !== start && at - first.at <= 32)
        velocity = distance / 32;
    }
    // A deliberate flick back cancels even after crossing the distance threshold.
    const commit =
      velocity > -0.5 &&
      (distance >= 80 || (distance >= 26 && velocity >= 0.5));
    return { commit, velocity };
  }

  return { move, release };
}

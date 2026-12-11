// A local completion wakes optional work immediately. A bounded backoff also
// handles jobs started by another browser or integration.
const completions = new EventTarget();

export function notifyRunnerComplete() {
  completions.dispatchEvent(new Event("complete"));
}

export function waitForRunner(attempt: number): Promise<void> {
  return new Promise((resolve) => {
    const finish = () => {
      clearTimeout(timer);
      completions.removeEventListener("complete", finish);
      resolve();
    };
    const timer = setTimeout(
      finish,
      Math.min(60_000, 1200 * 2 ** Math.min(attempt, 6)),
    );
    completions.addEventListener("complete", finish, { once: true });
  });
}

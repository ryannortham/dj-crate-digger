import { api, ApiError } from "./api";
import { authEpoch } from "./auth";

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

/** These settings writes return 409 before making any change if the runner is busy. */
export async function writeWhenRunnerAvailable<T>(
  path: string,
  options: RequestInit,
) {
  const epoch = authEpoch();
  for (let attempt = 0; epoch === authEpoch(); attempt++) {
    try {
      return await api<T>(path, options);
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 409) throw error;
      await waitForRunner(attempt);
    }
  }
  throw new ApiError("This request belongs to a previous session.", 401);
}

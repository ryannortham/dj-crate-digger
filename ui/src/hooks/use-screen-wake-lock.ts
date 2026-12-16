import { useEffect, useState } from "react";
import { readStorage, writeStorage } from "@/lib/api";

const storageKey = "crate-digger-keep-awake";

export function useWakeLockPreference(mobile: boolean) {
  const supported =
    mobile && navigator.maxTouchPoints > 0 && !!navigator.wakeLock;
  const [enabled, setEnabled] = useState(
    () => readStorage(storageKey) !== "false",
  );
  return {
    keepAwake: supported ? enabled : undefined,
    onKeepAwakeChange: (value: boolean) => {
      setEnabled(value);
      writeStorage(storageKey, String(value));
    },
  };
}

export function useScreenWakeLock(active: boolean) {
  useEffect(() => {
    if (!active || !navigator.wakeLock) return;

    // Each visible interval owns its request, even if it resolves after a pause
    // or after a new interval has started.
    let request: Promise<WakeLockSentinel | null> | undefined;
    function release() {
      void request?.then((lock) => lock?.release()).catch(() => {});
      request = undefined;
    }
    function sync() {
      // Chromium can revoke the lock without delivering a hidden event.
      // A return to the foreground must start a fresh request either way.
      release();
      if (document.visibilityState !== "visible") return;
      // The browser can deny a lock (e.g. battery saver). Respect that decision
      // until playback resumes or the app returns to the foreground.
      request = navigator.wakeLock.request("screen").catch(() => null);
    }

    sync();
    document.addEventListener("visibilitychange", sync);
    return () => {
      document.removeEventListener("visibilitychange", sync);
      release();
    };
  }, [active]);
}

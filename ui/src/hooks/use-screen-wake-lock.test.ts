import { cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useScreenWakeLock } from "./use-screen-wake-lock";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  Reflect.deleteProperty(navigator, "wakeLock");
});

function setup() {
  const visibility = vi
    .spyOn(document, "visibilityState", "get")
    .mockReturnValue("visible");
  function show(state: DocumentVisibilityState) {
    visibility.mockReturnValue(state);
    document.dispatchEvent(new Event("visibilitychange"));
  }
  const release = vi.fn().mockResolvedValue(undefined);
  const request = vi.fn().mockResolvedValue({ release });
  Object.defineProperty(navigator, "wakeLock", {
    configurable: true,
    value: { request },
  });
  return { show, request, release };
}

it("holds one lock per visible playback interval and releases it on pause or unmount", async () => {
  const { show, request, release } = setup();
  const { rerender, unmount } = renderHook(useScreenWakeLock, {
    initialProps: false,
  });
  show("hidden");
  rerender(true);
  expect(request).not.toHaveBeenCalled();
  show("visible");
  rerender(true);
  expect(request).toHaveBeenCalledExactlyOnceWith("screen");
  show("hidden");
  await vi.waitFor(() => expect(release).toHaveBeenCalledTimes(1));
  show("visible");
  expect(request).toHaveBeenCalledTimes(2);
  rerender(false);
  await vi.waitFor(() => expect(release).toHaveBeenCalledTimes(2));
  show("hidden");
  show("visible");
  expect(request).toHaveBeenCalledTimes(2);
  rerender(true);
  unmount();
  await vi.waitFor(() => expect(release).toHaveBeenCalledTimes(3));
});

it("reacquires on return even if the browser omitted the hidden event", async () => {
  const { request, show } = setup();
  const revoked = { released: true, release: vi.fn() };
  request.mockResolvedValueOnce(revoked);
  renderHook(() => useScreenWakeLock(true));
  show("visible");
  expect(request).toHaveBeenCalledTimes(2);
  await vi.waitFor(() => expect(revoked.release).toHaveBeenCalledOnce());
});

it("releases a late grant without releasing the newer lock", async () => {
  const { request, release, show } = setup();
  let grant!: (lock: { release: () => Promise<void> }) => void;
  const late = new Promise((resolve) => {
    grant = resolve;
  });
  request.mockReturnValueOnce(late);
  renderHook(() => useScreenWakeLock(true));
  show("hidden");
  show("visible");
  const staleRelease = vi.fn().mockResolvedValue(undefined);
  grant({ release: staleRelease });
  await late;
  await Promise.resolve();
  expect(staleRelease).toHaveBeenCalledOnce();
  expect(release).not.toHaveBeenCalled();
});

it("tolerates unsupported browsers and retries a denial only on a new interval", async () => {
  const { rerender } = renderHook(useScreenWakeLock, { initialProps: true });
  rerender(false);
  const { request, show } = setup();
  request.mockRejectedValueOnce(
    new DOMException("Battery saver", "NotAllowedError"),
  );
  rerender(true);
  await Promise.resolve();
  rerender(true);
  expect(request).toHaveBeenCalledOnce();
  show("hidden");
  show("visible");
  expect(request).toHaveBeenCalledTimes(2);
});

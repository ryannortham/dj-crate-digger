import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import {
  beginArtwork,
  finishArtwork,
  portraitKey,
  updateArtworkPending,
  useArtworkPending,
} from "./artwork-pending";

afterEach(() => {
  cleanup();
  finishArtwork([1, 2]);
});
it("settles a shared portrait on active and queued pages together", () => {
  const key = portraitKey(7);
  beginArtwork(1, [key]);
  beginArtwork(2, [key]);
  const state = renderHook(() => useArtworkPending(key));
  expect(state.result.current).toBe(true);
  act(() => {
    updateArtworkPending([1], new Set(), [7]);
  });
  expect(state.result.current).toBe(false);
});

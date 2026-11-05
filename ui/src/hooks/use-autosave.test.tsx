import type { SettingValue } from "@/lib/types";
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { drafts, flushDrafts } from "@/lib/autosave";
import { useAutosave } from "./use-autosave";

afterEach(() => {
  cleanup();
  drafts.clear();
});
it("flushes when navigating away and restores the saved draft on remount", async () => {
  const write = vi.fn(async (value: SettingValue) => value);
  const hook = renderHook(() => useAutosave("test", "old", write));
  act(() => hook.result.current.edit("new", null));
  expect(hook.result.current.value).toBe("new");
  hook.unmount();
  await flushDrafts();
  const next = renderHook(() => useAutosave("test", "old", write));
  expect(next.result.current.value).toBe("new");
  expect(write.mock.calls).toEqual([["new"]]);
});

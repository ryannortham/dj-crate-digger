import type { SettingValue } from "@/lib/types";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Draft, drafts, flushDrafts, getDraft, serialise } from "./autosave";

afterEach(() => {
  drafts.clear();
  vi.useRealTimers();
});
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}
describe("autosave", () => {
  it("opening a custom value does not write or round it", async () => {
    const write = vi.fn(async (value: SettingValue) => value);
    const draft = new Draft(0.1333333333, write);
    expect(await draft.flush()).toBe(true);
    expect(write).not.toHaveBeenCalled();
    expect(draft.getSnapshot().value).toBe(0.1333333333);
  });
  it("debounces typing into one write", async () => {
    vi.useFakeTimers();
    const write = vi.fn(async (value: SettingValue) => value);
    const draft = new Draft("", write);
    draft.edit("a");
    draft.edit("ab");
    draft.edit("abc");
    await vi.advanceTimersByTimeAsync(700);
    expect(write.mock.calls).toEqual([["abc"]]);
    expect(draft.getSnapshot()).toEqual({
      value: "abc",
      saving: false,
      error: "",
    });
  });
  it("flushes the newest edit after an in-flight response", async () => {
    const first = deferred<string>();
    const write = vi
      .fn()
      .mockImplementationOnce(() => first.promise)
      .mockImplementation(async (value: SettingValue) => value);
    const draft = new Draft("old", write);
    draft.edit("first", null);
    const saving = draft.flush();
    await Promise.resolve();
    draft.edit("second", null);
    first.resolve("first");
    await saving;
    expect(write.mock.calls).toEqual([["first"], ["second"]]);
    expect(draft.getSnapshot().value).toBe("second");
  });
  it("retains a failed draft and retries it explicitly", async () => {
    const write = vi
      .fn()
      .mockRejectedValueOnce(Error("offline"))
      .mockResolvedValue("new");
    const draft = new Draft("old", write);
    draft.edit("new", null);
    expect(await draft.flush()).toBe(false);
    expect(draft.getSnapshot().value).toBe("new");
    expect(draft.getSnapshot().error).toBe("offline");
    expect(await draft.flush()).toBe(true);
    expect(draft.getSnapshot().error).toBe("");
  });
  it("writes a reverted value after an uncertain save", async () => {
    const write = vi
      .fn()
      .mockRejectedValueOnce(Error("response lost"))
      .mockResolvedValue("old");
    const draft = new Draft("old", write);
    draft.edit("new", null);
    await draft.flush();
    draft.edit("old", null);
    await draft.flush();
    expect(write.mock.calls).toEqual([["new"], ["old"]]);
  });
  it("navigation flushes detached drafts and keeps their identities", async () => {
    const write = vi.fn(async (value: SettingValue) => value);
    const draft = getDraft("connection/test", "old", write);
    draft.edit("new", null);
    await flushDrafts("connection/");
    expect(getDraft("connection/test", "stale", write)).toBe(draft);
    expect(write).toHaveBeenCalledWith("new");
  });
  it("serialises separate fields even when an earlier write fails", async () => {
    const first = deferred<void>();
    const calls: string[] = [];
    const a = serialise(async () => {
      calls.push("a");
      await first.promise;
      throw Error("failed");
    }).catch(() => {});
    const b = serialise(async () => calls.push("b"));
    await Promise.resolve();
    expect(calls).toEqual(["a"]);
    first.resolve();
    await Promise.all([a, b]);
    expect(calls).toEqual(["a", "b"]);
  });
});

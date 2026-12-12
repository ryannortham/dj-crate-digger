import { afterEach, expect, it, vi } from "vitest";
import { initialOwnerState } from "./auth";

afterEach(() => {
  delete window.crateDiggerOwnerState;
  vi.unstubAllGlobals();
});

it("consumes the early owner check once and checks the live session again on refresh", async () => {
  const read = vi
    .fn()
    .mockResolvedValue(Response.json({ authenticated: false }));
  vi.stubGlobal("fetch", read);
  window.crateDiggerOwnerState = Promise.resolve(
    Response.json({ authenticated: true }),
  );
  expect((await initialOwnerState()).authenticated).toBe(true);
  expect(read).not.toHaveBeenCalled();
  expect((await initialOwnerState()).authenticated).toBe(false);
  expect(read).toHaveBeenCalledOnce();
});

it("retries the owner check when the initial connection fails", async () => {
  const read = vi
    .fn()
    .mockResolvedValue(Response.json({ authenticated: true }));
  vi.stubGlobal("fetch", read);
  window.crateDiggerOwnerState = Promise.resolve(null);
  expect((await initialOwnerState()).authenticated).toBe(true);
  expect(read).toHaveBeenCalledOnce();
});

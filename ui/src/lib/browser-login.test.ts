import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { toast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { browserLogin } from "./browser-login";
import type { Run } from "./types";

afterEach(() => vi.restoreAllMocks());
vi.mock("@/lib/api", () => ({
  api: vi.fn(),
  queryClient: { invalidateQueries: vi.fn().mockResolvedValue(undefined) },
}));
beforeEach(() => {
  vi.mocked(api).mockReset();
  vi.spyOn(toast, "update").mockImplementation(() => {});
});

const running = (url: string): Run => ({
  id: 1,
  kind: "integrations-login",
  status: "running",
  events: [{ event: "login", message: `Open ${url} (code PRIVATE-CODE)` }],
});

it("navigates the reserved tab once and verifies the connection after approval", async () => {
  const phase = vi.fn();
  const add = vi.spyOn(toast, "add").mockReturnValue("notice");
  vi.spyOn(toast, "close").mockImplementation(() => {});
  const popup = {
    closed: false,
    location: { replace: vi.fn() },
    close: vi.fn(),
  };
  const login = browserLogin({
    label: "Tidal",
    kind: "provider",
    name: "tidal",
    popup: popup as unknown as Window,
    onPhase: phase,
  });
  const run = running("https://login.tidal.com/activate/PRIVATE-CODE");
  login.update(run);
  login.update(run);
  expect(popup.location.replace).toHaveBeenCalledExactlyOnceWith(
    "https://login.tidal.com/activate/PRIVATE-CODE",
  );
  expect(add).toHaveBeenCalledTimes(1);
  expect(add.mock.calls[0][0].description).not.toContain("PRIVATE-CODE");
  vi.mocked(api).mockResolvedValue({
    status: "done",
    message: "Account verified.",
  });
  await login.finish({ ...run, status: "done", result: { logged_in: true } });
  expect(api).toHaveBeenCalledExactlyOnceWith(
    "/api/integrations/provider/tidal/check",
    { method: "POST" },
  );
  expect(popup.close).toHaveBeenCalledOnce();
  expect(phase).toHaveBeenLastCalledWith("checking");
  expect(add).toHaveBeenLastCalledWith(
    expect.objectContaining({
      description: "Tidal connected.",
      type: "success",
    }),
  );
});

it("reports a failed connection check without claiming the account is verified", async () => {
  const add = vi.spyOn(toast, "add").mockReturnValue("notice");
  vi.spyOn(toast, "close").mockImplementation(() => {});
  vi.mocked(api).mockResolvedValue({
    status: "failed",
    message: "Account access was rejected.",
  });
  const login = browserLogin({
    label: "SoundCloud",
    name: "soundcloud",
    kind: "provider",
  });
  await login.finish({
    ...running(""),
    status: "done",
    result: { logged_in: true },
  });
  expect(add).toHaveBeenLastCalledWith(
    expect.objectContaining({
      description: "Sign in to SoundCloud again.",
      type: "error",
    }),
  );
});

it("does not run a connection check when authorisation fails", async () => {
  vi.spyOn(toast, "add").mockReturnValue("notice");
  const login = browserLogin({
    label: "Tidal",
    name: "tidal",
    kind: "provider",
  });
  await login.finish({ ...running(""), status: "failed" });
  await login.finish({
    ...running(""),
    status: "done",
    result: { logged_in: false },
  });
  expect(api).not.toHaveBeenCalled();
});

it("resolves a restored login and reports a check that could not finish", async () => {
  const add = vi.spyOn(toast, "add").mockReturnValue("notice");
  vi.spyOn(toast, "close").mockImplementation(() => {});
  vi.mocked(api)
    .mockResolvedValueOnce([
      { name: "tidal", kind: "provider", label: "Tidal" },
    ])
    .mockRejectedValueOnce(new Error("offline"));
  const login = browserLogin({ label: "Your account" });
  await login.finish({
    ...running(""),
    params: { name: "tidal" },
    status: "done",
  });
  expect(api).toHaveBeenLastCalledWith(
    "/api/integrations/provider/tidal/check",
    { method: "POST" },
  );
  expect(add).toHaveBeenLastCalledWith(
    expect.objectContaining({
      description: "Couldn’t check Tidal. Try Test connection.",
      type: "error",
    }),
  );
});

it("keeps Cancel available when a tab is blocked or a run is restored", () => {
  const add = vi.spyOn(toast, "add").mockReturnValue("notice");
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  const login = browserLogin({ label: "SoundCloud", popup: null });
  login.update(running("https://secure.soundcloud.com/activate/PRIVATE-CODE"));
  expect(open).not.toHaveBeenCalled();
  const action: unknown = add.mock.calls[0][0].actionProps;
  expect(action).toHaveProperty("children", "Cancel");
  const update = vi.mocked(toast.update).mock.lastCall;
  expect(update?.[0]).toBe("notice");
  expect(update?.[1]).toHaveProperty("description.type", "span");
});

it("closes an unused tab on submission failure and ignores unsafe login links", () => {
  const add = vi.spyOn(toast, "add").mockReturnValue("notice");
  const popup = {
    closed: false,
    location: { replace: vi.fn() },
    close: vi.fn(),
  };
  const login = browserLogin({
    label: "Tidal",
    popup: popup as unknown as Window,
  });
  login.update(running(["javascript", "alert(1)"].join(":")));
  login.cancel();
  expect(add.mock.calls[0][0].description).toBe("Signing in to Tidal…");
  expect(popup.location.replace).not.toHaveBeenCalled();
  expect(popup.close).toHaveBeenCalledOnce();
});

it("requests server cancellation and skips testing a cancelled sign-in", async () => {
  const add = vi.spyOn(toast, "add").mockReturnValue("notice");
  vi.spyOn(toast, "close").mockImplementation(() => {});
  vi.mocked(api).mockResolvedValue({ result: { cancel_requested: true } });
  const popup = {
    closed: false,
    location: { replace: vi.fn() },
    close: vi.fn(),
  };
  const login = browserLogin({
    label: "Tidal",
    popup: popup as unknown as Window,
  });
  const run = running("https://login.tidal.com/activate/PRIVATE-CODE");
  login.update(run);
  (add.mock.calls[0][0].actionProps?.onClick as () => void)();
  await vi.waitFor(() => expect(popup.close).toHaveBeenCalled());
  expect(api).toHaveBeenCalledExactlyOnceWith("/api/runs/1/cancel", {
    method: "POST",
  });
  await login.finish({
    ...run,
    status: "done",
    result: { cancelled: true, logged_in: false },
  });
  expect(api).toHaveBeenCalledTimes(1);
  expect(add).toHaveBeenLastCalledWith(
    expect.objectContaining({
      description: "Tidal sign-in cancelled.",
      type: "info",
    }),
  );
});

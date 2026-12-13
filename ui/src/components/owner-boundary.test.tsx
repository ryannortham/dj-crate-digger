import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { OwnerBoundary } from "./owner-boundary";
import { broadcastLogout, expireAuth, setAuth } from "@/lib/auth";
import { clearDrafts, drafts, getDraft } from "@/lib/autosave";
import { queryClient } from "@/lib/api";

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});

afterEach(() => {
  cleanup();
  clearDrafts();
  queryClient.clear();
  vi.unstubAllGlobals();
  setAuth({ configured: true, authenticated: true, csrf: "fixture" });
});

it("checks for a remembered session as soon as a login tab becomes visible", async () => {
  let authenticated = false;
  const request = vi.fn(async () =>
    Response.json({ configured: true, authenticated, csrf: "fixture" }),
  );
  vi.stubGlobal("fetch", request);
  render(<OwnerBoundary>Saved library</OwnerBoundary>);
  await screen.findByRole("heading", { name: "Sign in" });
  const username = screen.getByLabelText("Username");
  const password = screen.getByLabelText("Password");
  const card = username.closest('[data-mobile-panel="content"]');
  expect(card).toContainElement(password);
  expect(username).toHaveAttribute("autocomplete", "username");
  expect(password).toHaveAttribute("autocomplete", "current-password");
  authenticated = true;
  fireEvent(document, new Event("visibilitychange"));
  await screen.findByText("Saved library");
  expect(request).toHaveBeenCalledTimes(2);
});

it("hides expired data and preserves an unsaved draft until owner login", async () => {
  let authenticated = true;
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>().mockImplementation(async (url) => {
      if (typeof url === "string" && url.endsWith("/login"))
        authenticated = true;
      return new Response(
        JSON.stringify({
          configured: true,
          authenticated,
          csrf: "fixture",
          username: "owner",
        }),
      );
    }),
  );
  const draft = getDraft("settings:test", "saved", vi.fn());
  draft.edit("unsaved", null);
  render(
    <OwnerBoundary>
      <p>Secret library</p>
    </OwnerBoundary>,
  );
  await screen.findByText("Secret library");
  authenticated = false;
  act(() => expireAuth());
  await screen.findByRole("heading", { name: "Sign in" });
  expect(screen.queryByText("Secret library")).not.toBeInTheDocument();
  expect(drafts.get("settings:test")?.getSnapshot().value).toBe("unsaved");
  fireEvent.change(screen.getByLabelText("Username"), {
    target: { value: "owner" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "fixture password" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByText("Secret library");
  expect(drafts.get("settings:test")?.getSnapshot().value).toBe("unsaved");
});

it("explicit logout removes drafts, cancels delayed saves and clears cached library data", async () => {
  let authenticated = true;
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>().mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            configured: true,
            authenticated,
            csrf: "fixture",
          }),
        ),
    ),
  );
  render(
    <OwnerBoundary>
      <p>Secret library</p>
    </OwnerBoundary>,
  );
  await screen.findByText("Secret library");
  const write = vi.fn().mockResolvedValue("unsaved");
  getDraft("settings:test", "saved", write).edit("unsaved", 25);
  queryClient.setQueryData(["private"], "secret");
  authenticated = false;
  act(() => broadcastLogout());
  await screen.findByRole("heading", { name: "Sign in" });
  expect(drafts.size).toBe(0);
  expect(queryClient.getQueryData(["private"])).toBeUndefined();
  await new Promise((resolve) => setTimeout(resolve, 30));
  expect(write).not.toHaveBeenCalled();
});

it("hides an expired session locally when the server is unreachable", async () => {
  vi.useFakeTimers();
  const expires = (Date.now() + 1000) / 1000;
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            configured: true,
            authenticated: true,
            csrf: "fixture",
            expires,
          }),
        ),
      )
      .mockRejectedValue(new Error("Offline")),
  );
  try {
    await act(async () => {
      render(
        <OwnerBoundary>
          <p>Secret library</p>
        </OwnerBoundary>,
      );
    });
    expect(screen.getByText("Secret library")).toBeVisible();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1001);
    });
    expect(screen.queryByText("Secret library")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});

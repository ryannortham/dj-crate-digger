import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RunBanner, RunsProvider, useRuns } from "./runs";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
function Harness() {
  const runs = useRuns();
  return (
    <>
      <button onClick={() => void runs.start("sync")}>Dig</button>
      <button onClick={() => void runs.start("playlist-sync")}>Playlist</button>
      <output>{runs.busy ? "Busy" : "Idle"}</output>
      <RunBanner openActivity={() => {}} />
    </>
  );
}
function mount(onComplete = vi.fn()) {
  return render(
    <RunsProvider onComplete={onComplete}>
      <Harness />
    </RunsProvider>,
  );
}
it("cancelling playlist confirmation makes no request", () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  mount();
  fireEvent.click(screen.getByText("Playlist"));
  expect(screen.getByRole("alertdialog")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(fetch).not.toHaveBeenCalled();
});
it("submits a confirmed playlist exactly once", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValue(
      new Response('{"id":1,"kind":"playlist-sync","status":"done"}'),
    );
  vi.stubGlobal("fetch", fetch);
  const complete = vi.fn();
  mount(complete);
  fireEvent.click(screen.getByText("Playlist"));
  fireEvent.click(screen.getByRole("button", { name: "Update playlist" }));
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(1));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
    kind: "playlist-sync",
    params: {},
  });
});
it("blocks a second task while submission is pending", async () => {
  let resolve!: (response: Response) => void;
  const fetch = vi.fn(
    () =>
      new Promise<Response>((done) => {
        resolve = done;
      }),
  );
  vi.stubGlobal("fetch", fetch);
  mount();
  fireEvent.click(screen.getByText("Dig"));
  fireEvent.click(screen.getByText("Dig"));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(screen.getByText("Busy")).toBeVisible();
  await act(async () =>
    resolve(new Response('{"id":1,"kind":"sync","status":"done"}')),
  );
  expect(screen.getByText("Idle")).toBeVisible();
});
it("a polling failure keeps the lock and allows checking the same task", async () => {
  vi.useFakeTimers();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(
      new Response('{"id":7,"kind":"sync","status":"running"}'),
    )
    .mockRejectedValueOnce(Error("offline"))
    .mockResolvedValueOnce(
      new Response('{"id":7,"kind":"sync","status":"done"}'),
    );
  vi.stubGlobal("fetch", fetch);
  mount();
  await act(async () => fireEvent.click(screen.getByText("Dig")));
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Busy")).toBeVisible();
  fireEvent.click(screen.getByText("Dig"));
  expect(fetch).toHaveBeenCalledTimes(2);
  await act(async () =>
    fireEvent.click(screen.getByRole("button", { name: "Check again" })),
  );
  await act(async () => vi.advanceTimersByTimeAsync(1200));
  expect(screen.getByText("Idle")).toBeVisible();
  expect(fetch.mock.calls.map((call) => call[0])).toEqual([
    "/api/runs",
    "/api/runs/7",
    "/api/runs/7",
  ]);
});

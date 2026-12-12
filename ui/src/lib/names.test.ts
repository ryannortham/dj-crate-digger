import { expect, it, vi } from "vitest";
import { queryClient } from "./api";
import { editNames, type NamesData } from "./names";
import { notifyRunnerComplete } from "./runner-wait";

it("keeps an artist group removal pending until the runner accepts it", async () => {
  vi.useFakeTimers();
  const fetch = vi
    .spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(new Response("{}", { status: 409 }))
    .mockResolvedValueOnce(new Response("{}"));
  const rule = { name: "Artist", variants: ["Alias"] };
  queryClient.setQueryData<NamesData>(["names"], { items: [rule], people: [] });
  try {
    const saved = editNames(rule, true);
    await vi.advanceTimersByTimeAsync(0);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(queryClient.getQueryData<NamesData>(["names"])?.items).toEqual([]);
    notifyRunnerComplete();
    await saved;
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(fetch.mock.calls[1]).toEqual(fetch.mock.calls[0]);
    expect(queryClient.getQueryData<NamesData>(["names"])?.items).toEqual([]);
  } finally {
    queryClient.clear();
    fetch.mockRestore();
    vi.useRealTimers();
  }
});

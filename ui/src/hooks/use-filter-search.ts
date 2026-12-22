import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { FilterValue } from "@/lib/filters";
import { useMobile } from "./use-mobile";

/** Keep unfinished searches through profile visits and shell changes, in memory only. */
export function useFilterSearch(scope: string, liveFilters?: FilterValue[]) {
  const client = useQueryClient();
  const key = ["filter-search", scope];
  const live = useMobile() && liveFilters;
  const [value, setValue] = useState(() =>
    live
      ? (live.find((filter) => filter.kind === "contains")?.value ?? "")
      : (client.getQueryData<string>(key) ?? ""),
  );
  function update(text: string) {
    // Controlled inputs need a synchronous update, even when cache notifications batch.
    setValue(text);
    // A phone's live search is already stored as a Contains filter.
    // Do not restore it a second time as an uncommitted desktop draft.
    client.setQueryData(key, live ? "" : text);
  }
  return [value, update] as const;
}

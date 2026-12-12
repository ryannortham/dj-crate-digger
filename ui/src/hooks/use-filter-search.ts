import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

/** Keep unfinished searches through profile visits and shell changes, in memory only. */
export function useFilterSearch(scope: string) {
  const client = useQueryClient();
  const key = ["filter-search", scope];
  const [value, setValue] = useState(
    () => client.getQueryData<string>(key) ?? "",
  );
  function update(text: string) {
    // Controlled inputs need a synchronous update, even when cache notifications batch.
    setValue(text);
    client.setQueryData(key, text);
  }
  return [value, update] as const;
}

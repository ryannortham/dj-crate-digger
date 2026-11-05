import { useState } from "react";
import type { FilterValue } from "@/lib/filters";

/** Saved filters start enabled; suspending them keeps the user's selection intact. */
export function useFilterWorkflow<Kind extends string>(
  filters: FilterValue<Kind>[],
) {
  const [enabled, setEnabled] = useState(() => filters.length > 0);
  return { enabled, setEnabled, appliedFilters: enabled ? filters : [] };
}

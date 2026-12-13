import { useMobile } from "./use-mobile";
import { useState } from "react";
import type { FilterValue } from "@/lib/filters";

/** On phones the funnel only controls disclosure. Desktop retains its suspension switch. */
export function useFilterWorkflow<Kind extends string>(
  filters: FilterValue<Kind>[],
) {
  const mobile = useMobile();
  const [enabled, setEnabled] = useState(() => filters.length > 0);
  return {
    enabled,
    setEnabled,
    appliedFilters: mobile || enabled ? filters : [],
  };
}

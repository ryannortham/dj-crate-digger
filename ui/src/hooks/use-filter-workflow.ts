import { useMobile } from "./use-mobile";
import { useCallback, useState, type SetStateAction } from "react";
import type { FilterValue } from "@/lib/filters";

/** Closing the desktop panel suspends its current filters. Closing the phone
 * panel only hides the controls. A change of layout never changes the query. */
export function useFilterWorkflow<Kind extends string>(
  filters: FilterValue<Kind>[],
) {
  const mobile = useMobile();
  const [open, setOpen] = useState(() => filters.length > 0);
  const [suspended, setSuspended] = useState<typeof filters>();
  const active = filters !== suspended;
  const enabled = open || (!mobile && active && filters.length > 0);
  const setEnabled = useCallback(
    (next: SetStateAction<boolean>) => {
      const show = typeof next === "function" ? next(enabled) : next;
      setOpen(show);
      setSuspended(!mobile && !show ? filters : undefined);
    },
    [enabled, filters, mobile],
  );
  return { enabled, setEnabled, appliedFilters: active ? filters : [] };
}

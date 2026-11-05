import { useQuery, useQueryClient } from "@tanstack/react-query";
import { readStorage, writeStorage } from "@/lib/api";
import type { FilterValue } from "@/lib/filters";

/** Each screen owns its storage key, validation/migration and navigation side effects. */
export function useStoredFilters<Kind extends string>(
  storageKey: string,
  parse: (value: unknown) => FilterValue<Kind>[],
  onChange?: (filters: FilterValue<Kind>[]) => void,
): [FilterValue<Kind>[], (filters: FilterValue<Kind>[]) => void] {
  const queryClient = useQueryClient();
  const read = () => {
    try {
      return parse(JSON.parse(readStorage(storageKey)));
    } catch {
      return [];
    }
  };
  const { data } = useQuery({
    queryKey: [storageKey],
    queryFn: read,
    initialData: read,
    enabled: false,
  });
  return [
    data,
    (next) => {
      onChange?.(next);
      writeStorage(storageKey, JSON.stringify(next));
      queryClient.setQueryData([storageKey], next);
    },
  ];
}

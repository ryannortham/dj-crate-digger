import type { ReactNode } from "react";

export interface FilterValue<Kind extends string = string> {
  kind: Kind;
  value: string;
  label: string;
}

export interface FilterOption<Kind extends string = string> {
  filter: FilterValue<Kind>;
  icon?: ReactNode;
  badge?: boolean;
  keywords?: string[];
}

export interface FilterGroup<Kind extends string = string> {
  label: string;
  options: FilterOption<Kind>[];
}

export function sameFilter(a: FilterValue, b: FilterValue) {
  return (
    a.kind === b.kind &&
    a.value.toLocaleLowerCase() === b.value.toLocaleLowerCase()
  );
}

export function containsFilter(term: string): FilterValue<"contains"> {
  return {
    kind: "contains",
    value: term.trim(),
    label: `Contains: ${term.trim()}`,
  };
}

export function matchingOptions<Kind extends string>(
  options: FilterOption<Kind>[],
  search: string,
) {
  const term = search.trim().toLocaleLowerCase();
  return options.filter(({ filter, keywords }) =>
    [filter.label, ...(keywords ?? [])].some((value) =>
      value.toLocaleLowerCase().includes(term),
    ),
  );
}

export function addFilter<Kind extends string>(
  filters: FilterValue<Kind>[],
  next: FilterValue<Kind>,
) {
  return filters.some((filter) => sameFilter(filter, next))
    ? filters
    : [...filters, next];
}

/** Only the initial load locks controls; filtered empty results stay editable. */
export function filterControlsDisabled(
  total: number | undefined,
  filters: readonly unknown[],
  initialLoading = false,
) {
  return initialLoading || (total === 0 && filters.length === 0);
}

import type { ReactNode } from "react";

export interface FilterValue<Kind extends string = string> {
  kind: Kind;
  value: string;
  label: string;
}

export interface FilterOption<Kind extends string = string> {
  filter: FilterValue<Kind>;
  icon?: ReactNode;
  presentation?: "badge" | "badge-plain" | "genre";
  keywords?: string[];
  description?: string;
}

export const FILTER_OPTION_LIMIT = 50;

export interface FilterGroup<Kind extends string = string> {
  kind?: Kind;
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

/** Validate stored values, migrate domain-specific kinds, then keep the first equivalent filter. */
export function parseFilters<Kind extends string>(
  value: unknown,
  migrate: (filter: FilterValue) => FilterValue<Kind> | null,
): FilterValue<Kind>[] {
  if (!Array.isArray(value)) return [];
  const result: FilterValue<Kind>[] = [];
  for (const item of value as unknown[]) {
    if (
      !item ||
      typeof item !== "object" ||
      !("kind" in item) ||
      !("value" in item) ||
      !("label" in item) ||
      typeof item.kind !== "string" ||
      typeof item.value !== "string" ||
      !item.value ||
      typeof item.label !== "string"
    )
      continue;
    const filter = migrate({
      kind: item.kind,
      value: item.value,
      label: item.label,
    });
    if (filter && !result.some((other) => sameFilter(other, filter)))
      result.push(filter);
  }
  return result;
}

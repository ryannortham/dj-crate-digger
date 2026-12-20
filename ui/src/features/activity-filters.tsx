import { useFilterSearch } from "@/hooks/use-filter-search";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { runLabel, runNames } from "@/lib/format";
import {
  addFilter,
  filterControlsDisabled,
  matchingOptions,
  parseFilters,
  type FilterValue,
} from "@/lib/filters";
import type { Integration, Run } from "@/lib/types";
import { useStoredFilters } from "@/hooks/use-stored-filters";
import {
  FilterSearch,
  FilterChoicePicker,
  FilterBar,
  FilterPanel,
  type FilterOption,
  type FilterGroup,
} from "@/components/filters";
import { Collapsible } from "@/components/ui/collapsible";

type ActivityKind = "operation" | "status" | "integration";
export type ActivityFilterValue = FilterValue<ActivityKind>;
const statuses = [
  {
    value: "issues",
    label: "With issues",
    description: "Failures, blocked runs and enrichment warnings",
  },
  {
    value: "failed",
    label: "All failures",
    description: "Includes incomplete and cancelled runs",
  },
  {
    value: "incomplete",
    label: "Incomplete",
    description: "Partial results or failed assessment retries",
  },
  {
    value: "blocked",
    label: "Needs attention",
    description: "Blocked until you take action",
  },
  { value: "running", label: "Running" },
  {
    value: "done",
    label: "Complete",
    description: "Includes runs with warnings",
  },
];
const statusOptions: FilterOption<ActivityKind>[] = statuses.map(
  ({ value, label, description }) => ({
    filter: { kind: "status", value, label },
    description,
    keywords: [value],
  }),
);

export function operationKinds(value: string): string[] {
  return [
    ...new Set([
      value,
      ...Object.keys(runNames).filter(
        (kind) => runLabel(kind) === runLabel(value),
      ),
    ]),
  ];
}

function canonicalOperation(value: string) {
  return (
    Object.keys(runNames).find((kind) => runLabel(kind) === runLabel(value)) ||
    value
  );
}

function parseActivityFilters(value: unknown): ActivityFilterValue[] {
  return parseFilters(value, (filter) => {
    const { kind } = filter;
    if (!filter.value.trim()) return null;
    if (kind === "operation")
      return {
        ...filter,
        kind,
        value: canonicalOperation(filter.value),
        label: runLabel(filter.value),
      };
    if (kind === "integration") return { ...filter, kind };
    if (kind === "status")
      return (
        statusOptions.find((option) => option.filter.value === filter.value)
          ?.filter ?? null
      );
    return null;
  });
}

export function useActivityFilters() {
  return useStoredFilters("activity-filters", parseActivityFilters);
}

function integrationOptions(
  plugins: Integration[],
  items: Run[],
  selected: ActivityFilterValue[],
): FilterOption<ActivityKind>[] {
  const labels = new Map(plugins.map((plugin) => [plugin.name, plugin.label]));
  for (const run of items) {
    const names = [
      run.params?.name,
      run.params?.provider,
      run.params?.source,
      run.result?.name,
      ...Object.keys(run.result?.enrichment?.providers || {}),
    ];
    for (const name of names)
      if (typeof name === "string" && !labels.has(name)) labels.set(name, name);
  }
  for (const filter of selected)
    if (filter.kind === "integration" && !labels.has(filter.value))
      labels.set(filter.value, filter.label);
  return [...labels]
    .map(([value, label]) => ({
      filter: { kind: "integration" as const, value, label },
      keywords: [value],
    }))
    .sort((a, b) => a.filter.label.localeCompare(b.filter.label));
}

export function ActivityFilters({
  items,
  loaded = false,
  loading = false,
  filters,
  onChange,
  enabled,
  onEnabledChange,
}: {
  items: Run[];
  loaded?: boolean;
  loading?: boolean;
  filters: ActivityFilterValue[];
  onChange: (filters: ActivityFilterValue[]) => void;
  enabled: boolean;
  onEnabledChange: (enabled: boolean) => void;
}) {
  const [search, setSearch] = useFilterSearch("activity");
  const [initialised, setInitialised] = useState(loaded);
  if (loaded && !initialised) setInitialised(true);
  const controlsDisabled = filterControlsDisabled(
    loaded ? items.length : undefined,
    filters,
    loading && !initialised,
  );
  const [open, setOpen] = useState(false);
  const plugins = useQuery({
    queryKey: ["integrations", "activity-options"],
    queryFn: () => api<Integration[]>("/api/integrations"),
  });
  const operations: FilterOption<ActivityKind>[] = [
    ...new Set([
      ...Object.keys(runNames).map(canonicalOperation),
      ...items.map((run) => canonicalOperation(run.kind)),
      ...filters
        .filter((filter) => filter.kind === "operation")
        .map((filter) => canonicalOperation(filter.value)),
    ]),
  ]
    .map((value) => ({
      filter: { kind: "operation" as const, value, label: runLabel(value) },
      keywords: operationKinds(value),
    }))
    .sort((a, b) => a.filter.label.localeCompare(b.filter.label));
  const integrations = integrationOptions(plugins.data || [], items, filters);
  const groups: FilterGroup<ActivityKind>[] = [
    { label: "Operations", options: operations },
    { label: "Statuses", options: statusOptions },
    { label: "Integrations", options: integrations },
  ];
  const term = search.trim();
  if (
    term &&
    !groups.some((group) => matchingOptions(group.options, term).length)
  ) {
    groups[2].options = [
      ...integrations,
      { filter: { kind: "integration", value: term, label: term } },
    ];
  }
  const update = (next: FilterValue<ActivityKind | "contains">[]) =>
    onChange(parseActivityFilters(next));
  const add = (filter: FilterValue<ActivityKind | "contains">) =>
    update(addFilter<ActivityKind | "contains">(filters, filter));
  return (
    <Collapsible
      open={enabled}
      onOpenChange={onEnabledChange}
      className="activity-filters"
    >
      <div className="relative z-10 w-full max-w-sm">
        <FilterSearch<ActivityKind>
          disabled={controlsDisabled}
          label="Search logs"
          placeholder="Search logs…"
          suggestionsLabel="Matching log filters"
          search={search}
          onSearchChange={setSearch}
          open={open}
          onOpenChange={setOpen}
          groups={groups}
          filters={filters}
          onChange={update}
          onSelect={() => onEnabledChange(true)}
          allowContains={false}
          showGroupHeadings={false}
          panelOpen={enabled}
          onTogglePanel={() => onEnabledChange(!enabled)}
          panelId="activity-filter-bar"
          toggleLabel="Toggle log filters"
          loading={plugins.isFetching}
          error={plugins.isError}
          retry={() => void plugins.refetch()}
        />
      </div>
      <FilterPanel id="activity-filter-bar">
        <FilterBar
          disabled={controlsDisabled}
          label="Log filters"
          filters={filters}
          onChange={onChange}
        >
          <FilterChoicePicker<ActivityKind>
            label="Operation"
            pluralLabel="Operations"
            options={operations}
            filters={filters}
            onAdd={add}
          />
          <FilterChoicePicker<ActivityKind>
            label="Status"
            pluralLabel="Statuses"
            options={statusOptions}
            filters={filters}
            onAdd={add}
          />
          <FilterChoicePicker<ActivityKind>
            label="Integration"
            pluralLabel="Integrations"
            options={integrations}
            filters={filters}
            onAdd={add}
            error={plugins.isError}
            notice={
              plugins.isError
                ? "Integration list unavailable. Recorded names and exact-name search are still available."
                : undefined
            }
            retry={() => void plugins.refetch()}
          />
        </FilterBar>
      </FilterPanel>
    </Collapsible>
  );
}

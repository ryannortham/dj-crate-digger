import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { runLabel, runNames } from "@/lib/format";
import {
  addFilter,
  filterControlsDisabled,
  matchingOptions,
  sameFilter,
  type FilterValue,
} from "@/lib/filters";
import type { Integration, Run } from "@/lib/types";
import { useStoredFilters } from "@/hooks/use-stored-filters";
import {
  FilterSearch,
  FilterPicker,
  FilterBar,
  FilterPanel,
  type FilterOption,
  type FilterGroup,
} from "@/components/filters";
import { Collapsible } from "@/components/ui/collapsible";

type ActivityKind = "operation" | "status" | "integration";
export type ActivityFilterValue = FilterValue<ActivityKind>;
const statuses: ActivityFilterValue[] = [
  { kind: "status", value: "issues", label: "With issues" },
  { kind: "status", value: "running", label: "Running" },
  { kind: "status", value: "done", label: "Complete" },
  { kind: "status", value: "blocked", label: "Needs attention" },
  { kind: "status", value: "failed", label: "Failed / incomplete" },
];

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
  if (!Array.isArray(value)) return [];
  return value
    .filter(
      (filter: unknown): filter is ActivityFilterValue =>
        !!filter &&
        typeof filter === "object" &&
        "kind" in filter &&
        ["operation", "status", "integration"].includes(String(filter.kind)) &&
        "value" in filter &&
        typeof filter.value === "string" &&
        !!filter.value.trim() &&
        "label" in filter &&
        typeof filter.label === "string" &&
        (filter.kind !== "status" ||
          statuses.some((status) => status.value === filter.value)),
    )
    .map((filter) =>
      filter.kind === "operation"
        ? {
            ...filter,
            value: canonicalOperation(filter.value),
            label: runLabel(filter.value),
          }
        : filter,
    )
    .filter(
      (filter, index, all) =>
        all.findIndex((other) => sameFilter(other, filter)) === index,
    );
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

function ActivityPicker({
  label,
  pluralLabel,
  options,
  filters,
  onAdd,
  unavailable,
  retry,
}: {
  label: string;
  pluralLabel: string;
  options: FilterOption<ActivityKind>[];
  filters: ActivityFilterValue[];
  onAdd: (filter: FilterValue<ActivityKind | "contains">) => void;
  unavailable?: boolean;
  retry?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  return (
    <FilterPicker<ActivityKind>
      label={label}
      pluralLabel={pluralLabel}
      options={options}
      filters={filters}
      onAdd={onAdd}
      open={open}
      onOpenChange={setOpen}
      search={search}
      onSearchChange={setSearch}
      showOnEmpty
      searchable={false}
      allowContains={false}
      error={unavailable}
      retry={retry}
      notice={
        unavailable
          ? "Integration list unavailable. Recorded names and exact-name search are still available."
          : undefined
      }
    />
  );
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
  const [search, setSearch] = useState("");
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
  const statusOptions = statuses.map((filter) => ({ filter }));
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
          label="Search activity"
          placeholder="Search activity…"
          suggestionsLabel="Matching activity filters"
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
          toggleLabel="Toggle activity filters"
          loading={plugins.isFetching}
          error={plugins.isError}
          retry={() => void plugins.refetch()}
        />
      </div>
      <FilterPanel id="activity-filter-bar">
        <FilterBar
          disabled={controlsDisabled}
          label="Activity filters"
          filters={filters}
          onChange={onChange}
        >
          <ActivityPicker
            label="Operation"
            pluralLabel="Operations"
            options={operations}
            filters={filters}
            onAdd={add}
          />
          <ActivityPicker
            label="Status"
            pluralLabel="Statuses"
            options={statusOptions}
            filters={filters}
            onAdd={add}
          />
          <ActivityPicker
            label="Integration"
            pluralLabel="Integrations"
            options={integrations}
            filters={filters}
            onAdd={add}
            unavailable={plugins.isError}
            retry={() => void plugins.refetch()}
          />
        </FilterBar>
      </FilterPanel>
    </Collapsible>
  );
}

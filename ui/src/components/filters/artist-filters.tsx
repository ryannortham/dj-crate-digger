import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import {
  FILTER_OPTION_LIMIT,
  matchingOptions,
  sameFilter,
} from "@/lib/filters";
import { Portrait } from "@/components/artwork";
import type { Person } from "@/lib/types";
import {
  FilterPicker,
  type FilterOption,
  type FilterValue,
  type FilterGroup,
} from "@/components/filters";

export function useArtistPortraits(artistIds: string[], enabled = true) {
  return useQuery({
    queryKey: ["artist-filter-portraits", artistIds],
    enabled: enabled && artistIds.length > 0,
    queryFn: () =>
      api<{ people: Person[] }>(
        `/api/artwork?${new URLSearchParams(artistIds.map((id) => ["person_ids", id]))}`,
      ),
  });
}

export function artistPortrait(
  filter: FilterValue<string>,
  people: Person[] = [],
  compact = false,
) {
  if (filter.kind !== "artists") return undefined;
  return (
    <Portrait
      person={
        people.find((person) => String(person.person_id) === filter.value) ?? {
          name: filter.label,
          person_id: Number(filter.value),
        }
      }
      className={compact ? "size-4! [&>span]:text-[0.5rem]!" : undefined}
    />
  );
}
export function ArtistGenreFilterPicker<Kind extends string>({
  label,
  options,
  showOnEmpty = false,
  chips,
  onAdd,
  onRequest,
  loading,
  error,
  retry,
}: {
  label: string;
  options: FilterOption<Kind | "contains">[];
  showOnEmpty?: boolean;
  chips: FilterValue<Kind | "contains">[];
  onAdd: (filter: FilterValue<Kind | "contains">) => void;
  onRequest: () => void;
  loading: boolean;
  error: boolean;
  retry: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const visible =
    showOnEmpty || search.trim()
      ? matchingOptions(options, search).slice(0, FILTER_OPTION_LIMIT)
      : [];
  const portraits = useArtistPortraits(
    visible
      .filter(({ filter }) => filter.kind === "artists")
      .map(({ filter }) => filter.value),
    open,
  );
  return (
    <FilterPicker<Kind>
      label={label}
      options={options.map((option) => ({
        ...option,
        icon:
          option.icon ?? artistPortrait(option.filter, portraits.data?.people),
      }))}
      filters={chips}
      onAdd={onAdd}
      search={search}
      onSearchChange={(value) => {
        setSearch(value);
        if (value.trim()) onRequest();
      }}
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next && showOnEmpty) onRequest();
      }}
      showOnEmpty={showOnEmpty}
      loading={loading}
      error={error}
      retry={retry}
    />
  );
}

export function useArtistFilterGroups<Kind extends string>(
  groups: FilterGroup<Kind>[],
  search: string,
  filters: FilterValue<Kind>[],
  open: boolean,
): FilterGroup<Kind>[] {
  const artists = groups
    .flatMap((group) => group.options)
    .filter((option) => option.filter.kind === "artists");
  const matches = search.trim()
    ? matchingOptions(artists, search)
        .filter(
          ({ filter }) => !filters.some((chip) => sameFilter(chip, filter)),
        )
        .slice(0, FILTER_OPTION_LIMIT)
    : [];
  const portraits = useArtistPortraits(
    matches.map(({ filter }) => filter.value),
    open,
  );
  return groups.map((group) =>
    group.kind === "artists"
      ? {
          ...group,
          options: matches.map((option) => ({
            ...option,
            icon: artistPortrait(option.filter, portraits.data?.people),
          })),
        }
      : group,
  );
}

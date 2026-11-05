import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { matchingOptions, sameFilter } from "@/lib/filters";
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
  values,
  chips,
  onAdd,
  onRequest,
  loading,
  error,
  retry,
}: {
  label: "Artist" | "Genre";
  values: FilterValue<Kind | "contains">[];
  chips: FilterValue<Kind | "contains">[];
  onAdd: (filter: FilterValue<Kind | "contains">) => void;
  onRequest: () => void;
  loading: boolean;
  error: boolean;
  retry: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const options: FilterOption<Kind | "contains">[] = values.map((filter) => ({
    filter,
  }));
  const visible =
    label === "Genre" || search.trim()
      ? matchingOptions(options, search).slice(0, 50)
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
      options={options.map(({ filter }) => ({
        filter,
        icon: artistPortrait(filter, portraits.data?.people),
        badge: filter.kind === "genres" && filter.value !== "0",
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
        if (next && label === "Genre") onRequest();
      }}
      showOnEmpty={label === "Genre"}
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
        .slice(0, 50)
    : [];
  const portraits = useArtistPortraits(
    matches.map(({ filter }) => filter.value),
    open,
  );
  return groups.map((group) =>
    group.label === "Artists"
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

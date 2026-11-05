import { useState } from "react";
import {
  useQuery,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";
import { useArtistMatches } from "@/components/artist-search";
import { Portrait } from "@/components/artwork";
import { CommandGroup, CommandItem } from "@/components/ui/command";
import { api, json } from "@/lib/api";
import { saveLibraryLocation } from "@/lib/library-location";
import { addFilter, sameFilter, filterControlsDisabled } from "@/lib/filters";
import { useStoredFilters } from "@/hooks/use-stored-filters";
import {
  FilterSearch,
  FilterBar,
  type FilterValue,
} from "@/components/filters";
import {
  ArtistGenreFilterPicker,
  useArtistPortraits,
  artistPortrait,
  useArtistFilterGroups,
} from "@/components/filters/artist-filters";

import type { Person } from "@/lib/types";

type FilterKind = "artists" | "genres" | "contains";
export type ArtistFilterChip = FilterValue<FilterKind>;
type StoredFilterChip = Omit<ArtistFilterChip, "kind"> & {
  kind: FilterKind | "name_contains" | "genre_contains";
};
interface FilterOptions {
  artists: { id: number; name: string }[];
  genres: string[];
}
const key = "artist-directory-filters";
function useFilterOptions(enabled: boolean) {
  return useQuery({
    queryKey: ["people", "filter-options"],
    enabled,
    queryFn: () =>
      api<{ filter_options: FilterOptions }>(
        "/api/people?role=dj&limit=1&offset=0&filter_options=true",
      ),
  });
}
function parseArtistFilters(value: unknown): ArtistFilterChip[] {
  try {
    if (Array.isArray(value))
      return value
        .filter(
          (chip: unknown): chip is StoredFilterChip =>
            !!chip &&
            typeof chip === "object" &&
            "kind" in chip &&
            typeof chip.kind === "string" &&
            [
              "artists",
              "name_contains",
              "genres",
              "genre_contains",
              "contains",
            ].includes(chip.kind) &&
            "value" in chip &&
            typeof chip.value === "string" &&
            !!chip.value &&
            "label" in chip &&
            typeof chip.label === "string" &&
            (chip.kind !== "artists" || /^[1-9]\d*$/.test(chip.value)),
        )
        .map((chip): ArtistFilterChip =>
          chip.kind === "name_contains" || chip.kind === "genre_contains"
            ? {
                kind: "contains",
                value: chip.value,
                label: `Contains: ${chip.value}`,
              }
            : { kind: chip.kind, value: chip.value, label: chip.label },
        )
        .filter(
          (chip, index, all) =>
            all.findIndex((other) => sameFilter(other, chip)) === index,
        );
  } catch {
    /* Start with the full directory when saved filters are unavailable. */
  }
  return [];
}

export function useArtistFilters(scope = "artists") {
  return useStoredFilters(
    scope === "artists" ? key : "dig-history-filters",
    parseArtistFilters,
    (next) => {
      if (scope !== "artists") return;
      saveLibraryLocation("artists", {
        search: JSON.stringify(next),
        scrollTop: 0,
        count: 0,
      });
    },
  );
}
export function artistFilterParams(filters: ArtistFilterChip[], offset = 0) {
  const params = new URLSearchParams({
    role: "dj",
    offset: String(offset),
    limit: "30",
  });
  for (const filter of filters) params.append(filter.kind, filter.value);
  return params;
}

function artistValues(options: FilterOptions | undefined): ArtistFilterChip[] {
  return (options?.artists ?? []).map((artist) => ({
    kind: "artists",
    value: String(artist.id),
    label: artist.name,
  }));
}
function genreValues(options: FilterOptions | undefined): ArtistFilterChip[] {
  return (options?.genres ?? []).map((genre) => ({
    kind: "genres",
    value: genre,
    label: genre,
  }));
}
function useArtistFiltersDisabled(
  scope: string,
  source: string | undefined,
  chips: ArtistFilterChip[],
  enabled = true,
) {
  const { data, isPending } = useQuery<InfiniteData<{ total: number }>>({
    queryKey:
      scope === "artists"
        ? ["people", "dj", JSON.stringify(enabled ? chips : [])]
        : ["search-history", source, JSON.stringify(enabled ? chips : [])],
    enabled: false,
  });
  return filterControlsDisabled(data?.pages[0]?.total, chips, isPending);
}

export function ArtistDirectorySearch({
  scope = "artists",
  source,
  filtersOpen,
  onToggleFilters,
  onOpenFilters,
}: {
  scope?: string;
  source?: string;
  filtersOpen: boolean;
  onToggleFilters: () => void;
  onOpenFilters: () => void;
}) {
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [chips, setChips] = useArtistFilters(scope);
  const controlsDisabled = useArtistFiltersDisabled(
    scope,
    source,
    chips,
    filtersOpen,
  );
  const queryClient = useQueryClient();
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const catalogue = useArtistMatches(
    search.trim(),
    open && scope === "artists",
  );
  const suggestions = catalogue.matches.filter(
    (person) => person.person_id == null,
  );
  async function addArtist(person: Person) {
    if (saving) return;
    setSaving(true);
    setSaveError(null);
    try {
      const image = person.artwork?.[0];
      const saved = await api<Person>(
        "/api/people",
        json("POST", {
          name: person.name,
          provider: person.provider,
          external_id: person.external_id,
          artwork_url: image?.url,
        }),
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["people"] }),
        queryClient.invalidateQueries({ queryKey: ["search-people"] }),
      ]);
      setChips([
        { kind: "artists", value: String(saved.person_id), label: saved.name },
      ]);
      setSearch("");
      setOpen(false);
      onOpenFilters();
    } catch (error) {
      setSaveError(
        error instanceof Error ? error.message : "Could not add artist.",
      );
    } finally {
      setSaving(false);
    }
  }
  const options = useFilterOptions(open && !!search.trim());
  const groups = useArtistFilterGroups<FilterKind>(
    [
      {
        label: "Artists",
        options: artistValues(options.data?.filter_options).map((filter) => ({
          filter,
        })),
      },
      {
        label: "Genres",
        options: genreValues(options.data?.filter_options).map((filter) => ({
          filter,
          badge: true,
        })),
      },
    ],
    search,
    chips,
    open,
  );
  return (
    <div className="library-search-controls">
      <FilterSearch<FilterKind>
        label={scope === "artists" ? "Search artists" : "Search history"}
        placeholder={
          scope === "artists" ? "Search artists…" : "Search history…"
        }
        suggestionsLabel="Matching artists and genres"
        inputClassName="artist-directory-search"
        search={search}
        onSearchChange={setSearch}
        open={open}
        onOpenChange={setOpen}
        filters={chips}
        onChange={setChips}
        onSelect={onOpenFilters}
        groups={groups}
        panelOpen={filtersOpen}
        onTogglePanel={onToggleFilters}
        panelId={
          scope === "artists" ? "artist-filter-bar" : "history-filter-bar"
        }
        toggleLabel={
          scope === "artists"
            ? "Toggle artist filters"
            : "Toggle history filters"
        }
        disabled={saving || controlsDisabled}
        extraSuggestions={
          scope === "artists" ? (
            <>
              {!!suggestions.length && (
                <CommandGroup heading="Catalogue">
                  {suggestions.map((person) => (
                    <CommandItem
                      key={`${person.provider}:${person.external_id}`}
                      value={`catalogue:${person.provider}:${person.external_id}`}
                      aria-label={`Add ${person.name}`}
                      disabled={saving || controlsDisabled}
                      onSelect={() => void addArtist(person)}
                    >
                      <Portrait person={person} />
                      <span>
                        {person.name}
                        <small className="block text-muted-foreground">
                          {person.provider_label}
                        </small>
                      </span>
                    </CommandItem>
                  ))}
                </CommandGroup>
              )}
              {saving && (
                <p role="status" className="px-3 py-2 text-sm">
                  Adding artist…
                </p>
              )}
              {saveError && (
                <p role="alert" className="px-3 py-2 text-sm">
                  {saveError}
                </p>
              )}
            </>
          ) : undefined
        }
        loading={
          options.isFetching || (scope === "artists" && catalogue.fetching)
        }
        error={options.isError}
        retry={() => void options.refetch()}
      />
    </div>
  );
}

export function ArtistFilters({
  scope = "artists",
  source,
}: {
  scope?: string;
  source?: string;
}) {
  const [chips, setChips] = useArtistFilters(scope);
  const controlsDisabled = useArtistFiltersDisabled(scope, source, chips);
  const portraits = useArtistPortraits(
    chips.filter((chip) => chip.kind === "artists").map((chip) => chip.value),
  );
  const [requested, setRequested] = useState(false);
  const options = useFilterOptions(requested);
  const pickerProps = {
    chips,
    onAdd: (chip: ArtistFilterChip) => setChips(addFilter(chips, chip)),
    onRequest: () => setRequested(true),
    loading: options.isPending,
    error: options.isError,
    retry: () => void options.refetch(),
  };
  return (
    <FilterBar
      disabled={controlsDisabled}
      label={scope === "artists" ? "Artist filters" : "History filters"}
      filters={chips}
      onChange={setChips}
      renderIcon={(filter) =>
        artistPortrait(filter, portraits.data?.people, true)
      }
    >
      <ArtistGenreFilterPicker<FilterKind>
        label="Artist"
        values={artistValues(options.data?.filter_options)}
        {...pickerProps}
      />
      <ArtistGenreFilterPicker<FilterKind>
        label="Genre"
        values={genreValues(options.data?.filter_options)}
        {...pickerProps}
      />
    </FilterBar>
  );
}

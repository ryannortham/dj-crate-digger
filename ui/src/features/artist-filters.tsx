import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, Funnel, PlusCircle, X } from "lucide-react";
import { api, queryClient, readStorage, writeStorage } from "@/lib/api";
import { saveLibraryLocation } from "@/lib/library-location";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { InputGroup, InputGroupAddon } from "@/components/ui/input-group";
import { FieldActionButton } from "@/components/field-action-button";
import { Portrait } from "@/components/artwork";
import type { Person } from "@/lib/types";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  Command,
  CommandInput,
  CommandList,
  CommandEmpty,
  CommandGroup,
  CommandItem,
} from "@/components/ui/command";

type FilterKind = "artists" | "genres" | "contains";
export interface ArtistFilterChip {
  kind: FilterKind;
  value: string;
  label: string;
}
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
export function ArtistDirectorySearch({
  filtersOpen,
  onToggleFilters,
  onOpenFilters,
}: {
  filtersOpen: boolean;
  onToggleFilters: () => void;
  onOpenFilters: () => void;
}) {
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState("");
  const [chips, setChips] = useArtistFilters();
  const term = search.trim();
  const contains: ArtistFilterChip = {
    kind: "contains",
    value: term,
    label: `Contains: ${term}`,
  };
  const options = useFilterOptions(open && !!term);
  const matches = term
    ? (options.data?.filter_options.artists ?? [])
        .filter(
          (artist) =>
            artist.name
              .toLocaleLowerCase()
              .includes(term.toLocaleLowerCase()) &&
            !chips.some(
              (chip) =>
                chip.kind === "artists" && chip.value === String(artist.id),
            ),
        )
        .slice(0, 50)
    : [];
  const genres = term
    ? (options.data?.filter_options.genres ?? [])
        .filter(
          (genre) =>
            genre.toLocaleLowerCase().includes(term.toLocaleLowerCase()) &&
            !chips.some((chip) =>
              sameChip(chip, { kind: "genres", value: genre, label: genre }),
            ),
        )
        .slice(0, 50)
    : [];
  const firstMatch = !chips.some((chip) => sameChip(chip, contains))
    ? `contains:${term}`
    : matches.length
      ? `artist:${matches[0].id}`
      : genres.length
        ? `genre:${genres[0]}`
        : "";
  useEffect(() => setActive(firstMatch), [firstMatch, term]);
  const portraits = useArtistPortraits(
    matches.map((artist) => String(artist.id)),
    open,
  );
  function choose(chip: ArtistFilterChip) {
    if (!chips.some((existing) => sameChip(existing, chip)))
      setChips([...chips, chip]);
    setSearch("");
    setOpen(false);
    onOpenFilters();
  }
  return (
    <div className="library-search-controls">
      <Command
        className="relative h-auto overflow-visible bg-transparent"
        shouldFilter={false}
        value={active}
        onValueChange={setActive}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget))
            setOpen(false);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") setOpen(false);
          if (event.key === "ArrowDown" && term) setOpen(true);
        }}
      >
        <InputGroup className="artist-directory-search overflow-hidden rounded-lg border-transparent bg-card shadow-none dark:bg-card">
          <CommandInput
            variant="plain"
            data-slot="input-group-control"
            className="flex-1 rounded-none border-0 bg-transparent shadow-none focus-visible:ring-0 dark:bg-transparent"
            aria-label="Filter artists"
            placeholder="Filter artists…"
            aria-expanded={open && !!term}
            value={search}
            maxLength={200}
            onValueChange={(value) => {
              setSearch(value);
              setOpen(!!value.trim());
            }}
            onFocus={() => setOpen(!!term)}
            onKeyDown={(event) => {
              if (
                event.key === "Enter" &&
                (event.nativeEvent.isComposing || !open)
              ) {
                event.preventDefault();
                event.stopPropagation();
              }
            }}
          />
          <InputGroupAddon
            align="inline-end"
            className="self-stretch py-0 pr-0 has-[>button]:mr-0"
          >
            <FieldActionButton
              aria-label="Toggle artist filters"
              aria-expanded={filtersOpen}
              aria-controls="artist-filter-bar"
              tooltip="Filters"
              onKeyDown={(event) => event.stopPropagation()}
              onClick={() => {
                setOpen(false);
                onToggleFilters();
              }}
            >
              <Funnel className="size-4" />
            </FieldActionButton>
          </InputGroupAddon>
        </InputGroup>
        <CommandList
          hidden={!open || !term}
          className="dig-matches mt-2 rounded-md bg-popover shadow-md"
          label="Matching artists and genres"
          aria-busy={options.isFetching}
        >
          {term && (
            <CommandGroup>
              <CommandItem
                value={`contains:${term}`}
                disabled={chips.some((chip) => sameChip(chip, contains))}
                onSelect={() => choose(contains)}
              >
                Contains “{term}”
              </CommandItem>
            </CommandGroup>
          )}
          {(options.isPending || options.isError) && (
            <CommandGroup>
              {options.isPending && (
                <p
                  role="status"
                  className="px-3 py-2 text-sm text-muted-foreground"
                >
                  Loading artists…
                </p>
              )}
              {options.isError && (
                <div className="px-3 py-2 text-sm">
                  Couldn’t load artists.{" "}
                  <Button
                    variant="link"
                    size="sm"
                    onClick={() => void options.refetch()}
                  >
                    Retry
                  </Button>
                </div>
              )}
            </CommandGroup>
          )}
          {matches.length > 0 && (
            <CommandGroup heading="Artists">
              {matches.map((artist) => (
                <CommandItem
                  key={artist.id}
                  value={`artist:${artist.id}`}
                  aria-label={artist.name}
                  onSelect={() =>
                    choose({
                      kind: "artists",
                      value: String(artist.id),
                      label: artist.name,
                    })
                  }
                >
                  <Portrait
                    person={
                      portraits.data?.people.find(
                        (person) => person.person_id === artist.id,
                      ) ?? { name: artist.name, person_id: artist.id }
                    }
                  />
                  <span className="min-w-0 truncate">{artist.name}</span>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          {genres.length > 0 && (
            <CommandGroup heading="Genres">
              {genres.map((genre) => (
                <CommandItem
                  key={genre}
                  value={`genre:${genre}`}
                  aria-label={genre}
                  onSelect={() =>
                    choose({ kind: "genres", value: genre, label: genre })
                  }
                >
                  <Badge variant="secondary" className="max-w-full truncate">
                    {genre}
                  </Badge>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
        </CommandList>
      </Command>
    </div>
  );
}
function storedFilters(): ArtistFilterChip[] {
  try {
    const value: unknown = JSON.parse(readStorage(key));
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
            all.findIndex((other) => sameChip(other, chip)) === index,
        );
  } catch {
    /* Start with the full directory when saved filters are unavailable. */
  }
  return [];
}
export function useArtistFilters(): [
  ArtistFilterChip[],
  (value: ArtistFilterChip[]) => void,
] {
  const { data } = useQuery({
    queryKey: [key],
    queryFn: storedFilters,
    initialData: storedFilters,
    enabled: false,
  });
  return [
    data,
    (next) => {
      saveLibraryLocation("artists", {
        search: JSON.stringify(next),
        scrollTop: 0,
        count: 0,
      });
      writeStorage(key, JSON.stringify(next));
      queryClient.setQueryData([key], next);
    },
  ];
}
export function artistFilterParams(filters: ArtistFilterChip[], offset = 0) {
  const params = new URLSearchParams({
    role: "dj",
    offset: String(offset),
    limit: "30",
  });
  for (const chip of filters) params.append(chip.kind, chip.value);
  return params;
}
function sameChip(a: ArtistFilterChip, b: ArtistFilterChip) {
  return (
    a.kind === b.kind &&
    a.value.toLocaleLowerCase() === b.value.toLocaleLowerCase()
  );
}
function useArtistPortraits(artistIds: string[], enabled = true) {
  return useQuery({
    queryKey: ["artist-filter-portraits", artistIds],
    enabled: enabled && artistIds.length > 0,
    queryFn: () =>
      api<{ people: Person[] }>(
        `/api/artwork?${new URLSearchParams(artistIds.map((id) => ["person_ids", id]))}`,
      ),
  });
}
function FilterPicker({
  label,
  options,
  chips,
  onAdd,
  onRequest,
  loading,
  error,
  retry,
}: {
  label: "Artist" | "Genre";
  options: ArtistFilterChip[];
  chips: ArtistFilterChip[];
  onAdd: (chip: ArtistFilterChip) => void;
  onRequest: () => void;
  loading: boolean;
  error: boolean;
  retry: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const term = search.trim();
  const contains: ArtistFilterChip = {
    kind: "contains",
    value: term,
    label: `Contains: ${term}`,
  };
  const showMatches = label === "Genre" || !!term;
  const matches = showMatches
    ? options.filter((option) =>
        option.label.toLocaleLowerCase().includes(term.toLocaleLowerCase()),
      )
    : [];
  const visible = matches.slice(0, 50);
  const artistIds = visible
    .filter((option) => option.kind === "artists")
    .map((option) => option.value);
  const portraits = useArtistPortraits(artistIds, open);
  function choose(chip: ArtistFilterChip) {
    onAdd(chip);
    setSearch("");
    setOpen(false);
  }
  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next && label === "Genre") onRequest();
        if (!next) setSearch("");
      }}
    >
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className="border-dashed"
          aria-label={`Filter ${label.toLowerCase()}s`}
        >
          <PlusCircle />
          {label}s
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-96 max-w-[calc(100vw-2rem)] p-0"
        aria-label={`${label} filter`}
      >
        <Command shouldFilter={false} className="gap-2 p-2">
          <CommandInput
            variant="search"
            className="rounded-lg border-transparent bg-card shadow-none hover:bg-accent dark:bg-card dark:hover:bg-accent"
            aria-label={`Search ${label.toLowerCase()} filters`}
            placeholder={`Search ${label.toLowerCase()}s…`}
            value={search}
            onValueChange={(value) => {
              setSearch(value);
              if (value.trim()) onRequest();
            }}
            maxLength={200}
          />
          <CommandList hidden={!showMatches}>
            {loading && (
              <p
                className="px-3 py-2 text-sm text-muted-foreground"
                role="status"
              >
                Loading {label.toLowerCase()}s…
              </p>
            )}
            {error && (
              <div className="px-3 py-2 text-sm">
                Couldn’t load filter options.{" "}
                <Button variant="link" size="sm" onClick={retry}>
                  Retry
                </Button>
              </div>
            )}
            {!loading && !error && !term && !matches.length && (
              <CommandEmpty>No {label.toLowerCase()}s available.</CommandEmpty>
            )}
            <CommandGroup>
              {term && (
                <CommandItem
                  value={`contains-${term}`}
                  onSelect={() => choose(contains)}
                  disabled={chips.some((chip) => sameChip(chip, contains))}
                >
                  Contains “{term}”
                </CommandItem>
              )}
              {visible.map((option) => {
                const selected = chips.some((chip) => sameChip(chip, option));
                return (
                  <CommandItem
                    key={option.value}
                    value={option.value}
                    aria-label={option.label}
                    disabled={selected}
                    onSelect={() => choose(option)}
                  >
                    {option.kind === "artists" && (
                      <Portrait
                        person={
                          portraits.data?.people.find(
                            (person) =>
                              String(person.person_id) === option.value,
                          ) ?? {
                            name: option.label,
                            person_id: Number(option.value),
                          }
                        }
                      />
                    )}
                    {option.kind === "genres" ? (
                      <Badge
                        variant="secondary"
                        className="max-w-full truncate"
                      >
                        {option.label}
                      </Badge>
                    ) : (
                      <span className="truncate">{option.label}</span>
                    )}
                    {selected && <Check className="ml-auto" />}
                  </CommandItem>
                );
              })}
            </CommandGroup>
            {matches.length > 50 && (
              <p className="px-3 py-2 text-xs text-muted-foreground">
                Type to find more {label.toLowerCase()}s.
              </p>
            )}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
export function ArtistFilters() {
  const [chips, setChips] = useArtistFilters();
  const portraits = useArtistPortraits(
    chips.filter((chip) => chip.kind === "artists").map((chip) => chip.value),
  );
  const [requested, setRequested] = useState(false);
  const options = useFilterOptions(requested);
  const artists = options.data?.filter_options?.artists ?? [];
  const genres = options.data?.filter_options?.genres ?? [];
  function add(chip: ArtistFilterChip) {
    if (!chips.some((existing) => sameChip(existing, chip)))
      setChips([...chips, chip]);
  }
  return (
    <div
      className="flex min-w-0 flex-wrap items-center gap-2"
      role="group"
      aria-label="Artist filters"
    >
      <FilterPicker
        label="Artist"
        options={artists.map((artist) => ({
          kind: "artists",
          value: String(artist.id),
          label: artist.name,
        }))}
        chips={chips}
        onAdd={add}
        onRequest={() => setRequested(true)}
        loading={options.isPending}
        error={options.isError}
        retry={() => void options.refetch()}
      />
      <FilterPicker
        label="Genre"
        options={genres.map((genre) => ({
          kind: "genres",
          value: genre,
          label: genre,
        }))}
        chips={chips}
        onAdd={add}
        onRequest={() => setRequested(true)}
        loading={options.isPending}
        error={options.isError}
        retry={() => void options.refetch()}
      />
      {chips.map((chip, index) => (
        <Badge key={`${chip.kind}-${chip.value}`} variant="secondary" asChild>
          <button
            type="button"
            className="max-w-full whitespace-normal text-left hover:bg-secondary-hover"
            aria-label={`Remove ${chip.label} filter`}
            onClick={() => setChips(chips.filter((_, i) => i !== index))}
          >
            {chip.kind === "artists" && (
              <Portrait
                person={
                  portraits.data?.people.find(
                    (person) => String(person.person_id) === chip.value,
                  ) ?? { name: chip.label, person_id: Number(chip.value) }
                }
                className="size-4! [&>span]:text-[0.5rem]!"
              />
            )}
            <span className="min-w-0 break-words">{chip.label}</span>
            <X className="shrink-0" />
          </button>
        </Badge>
      ))}
      {!!chips.length && (
        <Button variant="ghost" size="sm" onClick={() => setChips([])}>
          Reset
          <X />
        </Button>
      )}
    </div>
  );
}

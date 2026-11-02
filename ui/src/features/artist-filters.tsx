import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, PlusCircle, Search, X } from "lucide-react";
import { api, queryClient, readStorage, writeStorage } from "@/lib/api";
import { saveLibraryLocation } from "@/lib/library-location";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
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

type FilterKind = "artists" | "name_contains" | "genres" | "genre_contains";
export interface ArtistFilterChip {
  kind: FilterKind;
  value: string;
  label: string;
}
interface FilterOptions {
  artists: { id: number; name: string }[];
  genres: string[];
}
const key = "artist-directory-filters";
const searchKey = "artist-directory-search";
export function artistDirectoryKey(filters: ArtistFilterChip[], search = "") {
  return search.trim()
    ? JSON.stringify({ filters, search: search.trim() })
    : JSON.stringify(filters);
}
export function useArtistDirectorySearch(): [string, (value: string) => void] {
  const { data } = useQuery({
    queryKey: [searchKey],
    queryFn: () => readStorage(searchKey),
    initialData: () => readStorage(searchKey),
    enabled: false,
  });
  return [
    data,
    (next) => {
      saveLibraryLocation("artists", {
        search: artistDirectoryKey(
          queryClient.getQueryData<ArtistFilterChip[]>([key]) ??
            storedFilters(),
          next,
        ),
        scrollTop: 0,
        count: 0,
      });
      writeStorage(searchKey, next);
      queryClient.setQueryData([searchKey], next);
    },
  ];
}
export function ArtistDirectorySearch() {
  const [search, setSearch] = useArtistDirectorySearch();
  return (
    <div className="library-search-controls">
      <div className="dig-history-search">
        <Search className="size-4 text-muted-foreground" aria-hidden="true" />
        <Input
          type="search"
          aria-label="Search artists"
          placeholder="Search artists…"
          className="border-transparent bg-card shadow-none hover:bg-accent dark:bg-card dark:hover:bg-accent"
          value={search}
          maxLength={200}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
    </div>
  );
}
function storedFilters(): ArtistFilterChip[] {
  try {
    const value: unknown = JSON.parse(readStorage(key));
    if (Array.isArray(value))
      return value.filter(
        (chip: unknown): chip is ArtistFilterChip =>
          !!chip &&
          typeof chip === "object" &&
          "kind" in chip &&
          typeof chip.kind === "string" &&
          ["artists", "name_contains", "genres", "genre_contains"].includes(
            chip.kind,
          ) &&
          "value" in chip &&
          typeof chip.value === "string" &&
          !!chip.value &&
          "label" in chip &&
          typeof chip.label === "string" &&
          (chip.kind !== "artists" || /^[1-9]\d*$/.test(chip.value)),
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
        search: artistDirectoryKey(next, readStorage(searchKey)),
        scrollTop: 0,
        count: 0,
      });
      writeStorage(key, JSON.stringify(next));
      queryClient.setQueryData([key], next);
    },
  ];
}
export function artistFilterParams(
  filters: ArtistFilterChip[],
  offset = 0,
  search = "",
) {
  const params = new URLSearchParams({
    role: "dj",
    offset: String(offset),
    limit: "30",
  });
  if (search.trim()) params.set("search", search.trim());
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
    kind: label === "Artist" ? "name_contains" : "genre_contains",
    value: term,
    label: `${label === "Artist" ? "Name" : "Genre"} contains: ${term}`,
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
                  {label === "Artist" ? "Name" : "Genre"} contains “{term}”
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
  const options = useQuery({
    queryKey: ["people", "filter-options"],
    enabled: requested,
    queryFn: () =>
      api<{ filter_options: FilterOptions }>(
        "/api/people?role=dj&limit=1&offset=0&filter_options=true",
      ),
  });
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

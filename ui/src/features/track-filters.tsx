import { useMobile } from "@/hooks/use-mobile";
import { useFilterSearch } from "@/hooks/use-filter-search";
import { labels } from "@/lib/format";
import { ReviewIcon } from "@/components/feedback-actions";
import {
  ArtistGenreFilterPicker,
  useArtistPortraits,
  artistPortrait,
  useArtistFilterGroups,
} from "@/components/filters/artist-filters";
import { useFilterWorkflow } from "@/hooks/use-filter-workflow";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, readStorage, writeStorage } from "@/lib/api";
import {
  addFilter,
  parseFilters,
  sameFilter,
  type FilterValue,
} from "@/lib/filters";
import {
  readLibraryLocation,
  saveLibraryLocation,
} from "@/lib/library-location";
import { useStoredFilters } from "@/hooks/use-stored-filters";
import {
  FilterSearch,
  FilterChoicePicker,
  FilterBar,
  type FilterGroup,
} from "@/components/filters";

type TrackFilterKind =
  "artists" | "genres" | "verdicts" | "outcomes" | "contains";
export type TrackFilter = FilterValue<TrackFilterKind>;
type LibraryTab = "queue" | "reviewed";
type Tab = LibraryTab | "downloads" | "download-history";
const statuses: TrackFilter[] = (["up", "dismiss", "down"] as const).map(
  (value) => ({ kind: "verdicts", value, label: labels[value] }),
);
const statusOptions = statuses.map((filter) => ({
  filter,
  icon: <ReviewIcon verdict={filter.value} />,
}));
const outcomeOptions = [
  { value: "failed", label: "Failed" },
  { value: "succeeded", label: "Complete" },
  { value: "cancelled", label: "Cancelled" },
].map(({ value, label }) => ({
  filter: { kind: "outcomes" as const, value, label },
}));

function parse(value: unknown, history = false): TrackFilter[] {
  return parseFilters(value, (filter) => {
    const { kind, value } = filter;
    if (!value.trim()) return null;
    if (history && kind === "outcomes")
      return (
        outcomeOptions.find((o) => o.filter.value === value)?.filter ?? null
      );
    if (kind === "verdicts")
      return statuses.find((status) => status.value === value) ?? null;
    if (
      kind === "contains" ||
      (kind === "artists" && /^[1-9]\d*$/.test(value)) ||
      (kind === "genres" && /^\d+$/.test(value))
    ) {
      return { ...filter, kind };
    }
    return null;
  });
}
export function useDownloadFilters(history = false) {
  return useStoredFilters(
    history ? "track-filters-download-history" : "track-filters-downloads",
    (value) => parse(value, history),
  );
}
export function trackFilterParams(filters: TrackFilter[]) {
  const params = new URLSearchParams();
  for (const filter of [...filters].sort((a, b) =>
    `${a.kind}:${a.value}`.localeCompare(`${b.kind}:${b.value}`),
  ))
    params.append(filter.kind, filter.value);
  return params.toString();
}
function useTrackFilters(tab: LibraryTab) {
  const key = `track-filters-${tab}`;
  useState(() => {
    if (readStorage(key)) return;
    const saved = readLibraryLocation(tab);
    const initial: TrackFilter[] = [];
    if (saved.search?.trim() && !saved.search.includes("="))
      initial.push({
        kind: "contains",
        value: saved.search.trim(),
        label: `Contains: ${saved.search.trim()}`,
      });
    if (tab === "queue" && saved.genreId != null)
      initial.push({
        kind: "genres",
        value: String(saved.genreId),
        label: saved.genreId ? "Saved genre" : "Unset",
      });
    writeStorage(key, JSON.stringify(initial));
  });
  return useStoredFilters(key, parse, (next) =>
    saveLibraryLocation(tab, {
      search: trackFilterParams(next),
      scrollTop: 0,
      count: 0,
    }),
  );
}
function useOptions(tab: Tab, enabled: boolean) {
  return useQuery({
    queryKey: ["library", "filter-options", tab],
    enabled,
    queryFn: () =>
      api<{
        filter_options: {
          artists: { id: number; name: string }[];
          genres: { id: number; name: string }[];
        };
      }>(
        `${tab === "download-history" ? "/api/downloads?tab=history&" : tab === "downloads" ? "/api/downloads?" : tab === "queue" ? "/api/queue?" : "/api/tracks/reviewed?"}limit=1&offset=0&filter_options=true`,
      ),
  });
}
function groupsFor(
  options: ReturnType<typeof useOptions>["data"],
  tab: Tab,
): FilterGroup<TrackFilterKind>[] {
  return [
    {
      kind: "artists",
      label: "Artists",
      options: (options?.filter_options?.artists ?? []).map((a) => ({
        filter: { kind: "artists", value: String(a.id), label: a.name },
      })),
    },
    {
      kind: "genres",
      label: "Genres",
      options: [
        {
          filter: { kind: "genres", value: "0", label: "Unset" },
          presentation: "badge-plain",
        },
        ...(options?.filter_options?.genres ?? []).map((g) => ({
          filter: {
            kind: "genres" as const,
            value: String(g.id),
            label: g.name,
          },
          presentation: "genre" as const,
        })),
      ],
    },
    ...(tab === "download-history"
      ? [
          {
            kind: "outcomes" as const,
            label: "Outcomes",
            options: outcomeOptions,
          },
        ]
      : []),
    ...(tab === "reviewed"
      ? [
          {
            kind: "verdicts" as const,
            label: "Review statuses",
            options: statusOptions,
          },
        ]
      : []),
  ];
}
export function TrackFilterSearch({
  tab,
  filters,
  onChange,
  enabled,
  onEnabledChange,
  disabled = false,
}: {
  tab: Tab;
  filters: TrackFilter[];
  onChange: (filters: TrackFilter[]) => void;
  enabled: boolean;
  onEnabledChange: (value: boolean) => void;
  disabled?: boolean;
}) {
  const [search, setSearch] = useFilterSearch(tab, filters);
  const [open, setOpen] = useState(false);
  const options = useOptions(tab, open && !!search.trim());
  const groups = useArtistFilterGroups(
    groupsFor(options.data, tab),
    search,
    filters,
    open,
  );
  return (
    <div className="library-search-controls">
      <FilterSearch<TrackFilterKind>
        disabled={disabled}
        label="Search tracks"
        placeholder="Search tracks…"
        suggestionsLabel="Matching track filters"
        inputClassName="artist-directory-search"
        search={search}
        onSearchChange={setSearch}
        open={open}
        onOpenChange={setOpen}
        groups={groups}
        filters={filters}
        onChange={onChange}
        onSelect={() => onEnabledChange(true)}
        panelOpen={enabled}
        onTogglePanel={() => onEnabledChange(!enabled)}
        panelId="track-filter-bar"
        toggleLabel="Toggle track filters"
        loading={options.isFetching}
        error={options.isError}
        retry={() => void options.refetch()}
      />
    </div>
  );
}
export function TrackFilters({
  total,
  tab,
  filters,
  onChange,
  disabled = false,
}: {
  tab: Tab;
  filters: TrackFilter[];
  onChange: (filters: TrackFilter[]) => void;
  disabled?: boolean;
  total?: number;
}) {
  const [requested, setRequested] = useState(false);
  const options = useOptions(tab, requested);
  const mobile = useMobile();
  const groups = groupsFor(options.data, tab);
  const portraits = useArtistPortraits(
    filters
      .filter((filter) => filter.kind === "artists")
      .map((filter) => filter.value),
  );
  const displayed = filters.map(
    (filter) =>
      groups
        .flatMap((group) => group.options)
        .find((option) => sameFilter(option.filter, filter))?.filter ?? filter,
  );
  return (
    <FilterBar
      disabled={disabled}
      label="Track filters"
      filters={displayed}
      onChange={onChange}
      renderIcon={(filter) =>
        filter.kind === "verdicts" ? (
          <ReviewIcon verdict={filter.value} />
        ) : (
          artistPortrait(filter, portraits.data?.people, true)
        )
      }
    >
      {groups
        .filter((group) => group.kind === "artists" || group.kind === "genres")
        .map((group) => (
          <ArtistGenreFilterPicker<TrackFilterKind>
            key={group.label}
            label={group.kind === "artists" ? "Artist" : "Genre"}
            showOnEmpty={group.kind === "genres"}
            options={group.options}
            chips={filters}
            onAdd={(filter) => onChange(addFilter(filters, filter))}
            onRequest={() => setRequested(true)}
            loading={options.isPending}
            error={options.isError}
            retry={() => void options.refetch()}
          />
        ))}
      {(tab === "reviewed" || tab === "download-history") && (
        <FilterChoicePicker<TrackFilterKind>
          label={tab === "reviewed" ? "Review" : "Outcome"}
          pluralLabel={tab === "reviewed" ? "Review" : "Outcomes"}
          options={tab === "reviewed" ? statusOptions : outcomeOptions}
          filters={filters}
          onAdd={(filter) => onChange(addFilter(filters, filter))}
        />
      )}
      {mobile && filters.length > 0 && total !== undefined && (
        <span
          role="status"
          className="self-center text-sm text-muted-foreground"
        >
          {total} {total === 1 ? "track" : "tracks"}
        </span>
      )}
    </FilterBar>
  );
}

export function useTrackFilterWorkflow(tab: Tab) {
  const [queueFilters, setQueueFilters] = useTrackFilters("queue");
  const [reviewedFilters, setReviewedFilters] = useTrackFilters("reviewed");
  const queueWorkflow = useFilterWorkflow(queueFilters);
  const reviewedWorkflow = useFilterWorkflow(reviewedFilters);
  return tab === "queue"
    ? { ...queueWorkflow, filters: queueFilters, setFilters: setQueueFilters }
    : {
        ...reviewedWorkflow,
        filters: reviewedFilters,
        setFilters: setReviewedFilters,
      };
}

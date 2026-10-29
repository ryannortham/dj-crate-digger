import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert";
import { showErrorToast } from "@/components/error-toast";
import { Badge } from "@/components/ui/badge";
import { WorkspaceHeader } from "@/components/workspace-panel";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import {
  CircleAlert,
  ThumbsUp,
  Search,
  SkipForward,
  ThumbsDown,
  Pickaxe,
  LoaderCircle,
} from "lucide-react";
import { api, ApiError, json, queryClient } from "@/lib/api";
import {
  cacheDig,
  isOnDeck,
  personKey,
  profileUrl,
  removeSelector,
  saveSelectorReview,
} from "@/lib/digs";
import { dateLabel, labels, sourceCheckMessage } from "@/lib/format";
import type {
  HistoryPerson,
  Page,
  Person,
  PreparedDig,
  Run,
  Track,
  Verdict,
} from "@/lib/types";
import { useDebounced } from "@/hooks/use-debounced";
import { Portrait } from "@/components/artwork";
import { DigMural } from "@/components/dig-mural";
import { Accordion } from "@/components/ui/accordion";
import { InspectorSection } from "@/components/inspector-section";
import { TrackTitle } from "@/components/track-title";
import { TrackTransition } from "@/components/track-transition";
import { useScreenTransition } from "@/components/screen-transition";
import { Choice, ExternalLink, Failure, Loading } from "@/components/shared";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
} from "@/components/ui/sheet";
import { RunProgress, useRuns } from "./runs";
import {
  DigToggle,
  DigSelectionError,
  useDigSelection,
  useDigSource,
} from "./dig-toggle";
import { requestArtwork } from "./artwork-loader";
import { TrackPlaybackButton } from "./playback";

function historyDate(value?: string | null) {
  const date = new Date(value || "");
  if (Number.isNaN(date.getTime())) return dateLabel(value);
  return date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year:
      date.getFullYear() === new Date().getFullYear() ? undefined : "numeric",
  });
}
function SearchPeople({
  add,
  selected,
  disabled,
  text,
  onTextChange,
}: {
  add: (person: Person, refresh?: boolean) => Promise<boolean>;
  selected: Person[];
  disabled: boolean;
  text: string;
  onTextChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const search = text.trim();
  const query = useDebounced(search);
  const stored = useQuery({
    queryKey: ["search-people", search, "stored"],
    queryFn: () =>
      api<Page<Person>>(
        `/api/people/search?${new URLSearchParams({ query: search, limit: "10", catalogue: "false" })}`,
      ),
    enabled: !!search && open,
  });
  const found = useQuery({
    queryKey: ["search-people", query],
    queryFn: () =>
      api<Page<Person> & { errors?: { message: string }[] }>(
        `/api/people/search?${new URLSearchParams({ query, limit: "10" })}`,
      ),
    enabled: !!query && query === search && open,
  });
  const catalogue = query === search ? found.data?.items || [] : [];
  const local = (stored.data?.items || []).filter(
    (person) => person.person_id != null,
  );
  const database = local.length
    ? local
    : catalogue.filter((person) => person.person_id != null);
  const names = new Set(database.map(personKey));
  const matches = [
    ...database,
    ...catalogue
      .filter(
        (person) => person.person_id == null && !names.has(personKey(person)),
      )
      .slice(0, 3),
  ];
  const firstMatch = matches.length ? `0:${matches[0].name}` : "";
  useEffect(() => {
    setActive(firstMatch || `manual:${search}`);
  }, [search, firstMatch]);
  const fetching =
    submitting || stored.isFetching || query !== search || found.isFetching;
  const error = stored.error || (query === search ? found.error : null);
  const choose = async (person: Person) => {
    if (submitting || disabled) return;
    setSubmitting(true);
    try {
      const saved = await add(
        person,
        selected.some((item) => personKey(item) === personKey(person)),
      );
      if (saved) {
        onTextChange("");
        setOpen(false);
      }
    } finally {
      setSubmitting(false);
    }
  };
  const manual = !matches.some(
    (person) =>
      person.person_id != null &&
      personKey(person) === personKey({ name: text }),
  );
  const renderSearchMatches = () => (
    <CommandList
      hidden={!open}
      className="dig-matches mt-2 rounded-md bg-popover shadow-md"
      aria-busy={fetching}
      aria-label="Matching artists"
    >
      <CommandGroup>
        {matches.map((person, index) => (
          <CommandItem
            key={`${person.name}:${profileUrl(person)}:${index}`}
            disabled={disabled || submitting}
            value={`${index}:${person.name}`}
            onSelect={() => void choose(person)}
            aria-label={`Add ${person.name} to this dig`}
          >
            <Portrait person={person} />
            <span className="min-w-0">
              <span className="block truncate">{person.name}</span>
              {person.provider_label && (
                <small className="block text-muted-foreground">
                  {person.provider_label}
                </small>
              )}
            </span>
          </CommandItem>
        ))}
        {manual && (
          <CommandItem
            value={`manual:${text}`}
            onSelect={() => void choose({ name: text.trim() })}
            disabled={disabled || submitting}
            aria-label={`Add “${text.trim()}” anyway`}
          >
            Add “{text.trim()}” anyway
          </CommandItem>
        )}
        {fetching && (
          <p
            className="dig-search-status px-3 py-2 text-sm text-muted-foreground"
            role="status"
          >
            {submitting ? "Adding artist…" : "Searching…"}
          </p>
        )}
        {error && <Failure error={error} />}
      </CommandGroup>
    </CommandList>
  );
  return (
    <Command
      label="Add an artist or DJ"
      shouldFilter={false}
      value={active}
      onValueChange={setActive}
      className="dig-add h-auto overflow-visible bg-transparent"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") setOpen(false);
        if (event.key === "Enter" && !open) event.preventDefault();
        if (event.key === "ArrowDown" && text.trim()) setOpen(true);
      }}
    >
      <CommandInput
        variant="search"
        className="rounded-lg border-transparent bg-card shadow-none hover:bg-accent dark:bg-card dark:hover:bg-accent"
        placeholder="Add an artist..."
        aria-label="Add an artist or DJ"
        aria-expanded={open}
        value={text}
        disabled={disabled}
        readOnly={submitting}
        onValueChange={(value) => {
          onTextChange(value);
          setOpen(!!value.trim());
        }}
        onFocus={() => setOpen(!!text.trim())}
      />
      {renderSearchMatches()}
    </Command>
  );
}
function PersonLink({
  person,
  onPerson,
  className,
}: {
  person: Pick<Person, "name" | "person_id">;
  onPerson: (id: number) => void;
  className?: string;
}) {
  if (person.person_id == null)
    return <span className={className}>{person.name}</span>;
  return (
    <a
      className={className}
      href={`?view=people&person=${person.person_id}`}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
          return;
        event.preventDefault();
        onPerson(person.person_id!);
      }}
    >
      {person.name}
    </a>
  );
}
function HistoryRecommendations({
  tracks,
  play,
}: {
  tracks: HistoryPerson["recommendations"];
  play: (track: Track, tracks: Track[]) => void;
}) {
  const { data: reviews } = useQuery<
    Record<number, { verdict: Verdict | null | undefined }>
  >({
    queryKey: ["track-reviews"],
    initialData: {},
    enabled: false,
    gcTime: Infinity,
  });
  useEffect(() => {
    if (tracks?.length) void requestArtwork(tracks);
  }, [tracks]);
  const currentTracks = tracks?.map((track) =>
    reviews[track.track_id] ? { ...track, ...reviews[track.track_id] } : track,
  );
  return (
    <InspectorSection title="Recommended tracks">
      {tracks == null ? (
        <p>Recommendations weren't recorded for this older dig.</p>
      ) : !tracks.length ? (
        <p>No recommendations from this dig.</p>
      ) : (
        <ul className="dig-recommendations">
          {currentTracks!.map((track) => {
            const Icon = track.verdict
              ? {
                  up: ThumbsUp,
                  down: ThumbsDown,
                  dismiss: SkipForward,
                }[track.verdict]
              : null;
            return (
              <li
                key={track.track_id}
                className="dig-track song-card profile-recommendation"
              >
                <TrackPlaybackButton
                  track={track}
                  position={0}
                  artwork
                  onPlay={() => play(track, currentTracks!)}
                >
                  <TrackTitle track={track} />
                </TrackPlaybackButton>
                {Icon && (
                  <div className="dig-track-result">
                    <Hint content={labels[track.verdict!]}>
                      <span
                        className="dig-review"
                        data-verdict={track.verdict}
                        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to tooltip text or a scrollable region.
                        tabIndex={0}
                        role="img"
                        aria-label={labels[track.verdict!]}
                      >
                        <Icon className="size-4" />
                      </span>
                    </Hint>
                  </div>
                )}
                {track.model_fit != null && (
                  <Progress
                    className="dig-model-fit"
                    value={track.model_fit * 100}
                    aria-label={`Assessment for ${track.title}`}
                  />
                )}
              </li>
            );
          })}
        </ul>
      )}
    </InspectorSection>
  );
}
function HistoryFacts({ person }: { person: HistoryPerson }) {
  const count = person.set_count ?? person.sets?.length;
  return (
    <dl className="profile-metadata dig-history-metadata">
      <div>
        <dt>Last dig:</dt>
        <dd>
          <time
            dateTime={person.completed_at ?? person.checked_at}
            title={dateLabel(person.completed_at ?? person.checked_at)}
          >
            {historyDate(person.completed_at ?? person.checked_at)}
          </time>
        </dd>
      </div>
      <div>
        <dt>Sets checked:</dt>
        <dd>{count ?? "Unavailable"}</dd>
      </div>
      <div>
        <dt>Recommended:</dt>
        <dd>{person.recommendations?.length ?? 0}</dd>
      </div>
      {new Date(person.waiting_until || "") > new Date() && (
        <div>
          <dt>Cooldown until:</dt>
          <dd>
            <time
              dateTime={person.waiting_until}
              title={dateLabel(person.waiting_until)}
            >
              {historyDate(person.waiting_until)}
            </time>
          </dd>
        </div>
      )}
    </dl>
  );
}
function HistoryEntry({
  person,
  selected,
  onSelect,
  onPerson,
  selection,
  disabled,
}: {
  person: HistoryPerson;
  selected: boolean;
  onSelect: () => void;
  onPerson: (id: number) => void;
  selection: ReturnType<typeof useDigSelection>;
  disabled: boolean;
}) {
  return (
    <Card
      className="dig-history-person dig-person-card"
      data-selected={selected}
    >
      <div className="dig-history-summary">
        <Portrait
          person={person}
          className="dig-hero-image person-card-image"
        />
        <div className="dig-history-heading">
          <strong>
            <PersonLink
              person={person}
              onPerson={onPerson}
              className="dig-person-name"
            />
          </strong>
          <button
            type="button"
            className="dig-history-select"
            aria-pressed={selected}
            onClick={onSelect}
          >
            <span className="sr-only">View last dig for {person.name}</span>
          </button>
        </div>
        <div className="dig-history-results">
          <HistoryFacts person={person} />
        </div>
        <DigToggle
          person={person}
          selection={selection}
          className="dig-history-add"
          disabled={disabled}
        />
      </div>
    </Card>
  );
}
function DigCardsSkeleton({ history = false }: { history?: boolean }) {
  return (
    <div className={history ? "dig-history-list" : "dig-selectors dig-grid"}>
      {Array.from({ length: 6 }, (_, index) => (
        <Card
          key={index}
          className={
            history
              ? "dig-history-person-skeleton dig-person-card"
              : "dig-selector dig-person dig-person-card"
          }
        >
          {history ? (
            <div className="dig-history-summary">
              <Skeleton className="dig-hero-image person-card-image" />
              <div className="dig-history-heading">
                <Skeleton className="h-5 w-32 max-w-full" />
              </div>
              <div className="dig-history-results space-y-2">
                {[0, 1, 2, 3].map((row) => (
                  <Skeleton key={row} className="h-4 w-4/5" />
                ))}
              </div>
              <Skeleton className="dig-history-add-skeleton size-8" />
            </div>
          ) : (
            <>
              <Skeleton className="dig-hero-image person-card-image" />
              <div className="dig-selector-heading">
                <strong>
                  <Skeleton className="h-5 w-32 max-w-full" />
                </strong>
                <div className="review-actions flex shrink-0 gap-1">
                  <Skeleton className="size-8" />
                </div>
              </div>
              <div className="dig-selector-sets space-y-2">
                {[0, 1, 2].map((row) => (
                  <Skeleton key={row} className="h-4 w-4/5" />
                ))}
                <ul
                  className="profile-genre-tags dig-selector-genres"
                  aria-hidden="true"
                >
                  {["w-12", "w-16", "w-10"].map((width, tag) => (
                    <Badge key={tag} variant="secondary" asChild>
                      <li>
                        <Skeleton className={`h-4 ${width}`} />
                      </li>
                    </Badge>
                  ))}
                </ul>
              </div>
            </>
          )}
        </Card>
      ))}
    </div>
  );
}
function HistoryDetail({
  person,
  play,
  onPerson,
  sections,
  onSectionsChange,
}: {
  person: HistoryPerson;
  play: (track: Track, tracks: Track[]) => void;
  onPerson: (id: number) => void;
  sections: string[];
  onSectionsChange: (value: string[]) => void;
}) {
  return (
    <div className="dig-history-detail">
      <div className="detail-heading">
        <Portrait person={person} className="hero-cover" />
        <div className="detail-identity">
          <h2>
            <PersonLink person={person} onPerson={onPerson} />
          </h2>
          <p className="text-sm text-muted-foreground">
            Last dig: {historyDate(person.completed_at ?? person.checked_at)}
          </p>
        </div>
      </div>
      <Accordion
        key={person.name}
        className="dig-history-content"
        type="multiple"
        value={sections}
        onValueChange={onSectionsChange}
      >
        <InspectorSection title="Sets checked">
          {person.sets == null ? (
            <p>Set titles weren't saved for this older dig.</p>
          ) : !person.sets.length ? (
            <p>No new sets checked.</p>
          ) : (
            <ul className="dig-found-sets space-y-3">
              {person.sets.map((set, index) => (
                <li className="dig-set" key={index}>
                  <ExternalLink
                    className="dig-set-link"
                    href={set.url}
                    title={set.title}
                  >
                    {set.title}
                  </ExternalLink>
                </li>
              ))}
            </ul>
          )}
        </InspectorSection>
        <HistoryRecommendations
          tracks={
            person.recommendations ??
            ((person.set_count ?? person.sets?.length) === 0 ? [] : null)
          }
          play={play}
        />
      </Accordion>
    </div>
  );
}
interface HistoryLocation {
  source: string;
  search: string;
  selected: number | string;
  scrollTop: number;
  pages: number;
  sheetOpen: boolean;
  sections?: string[];
  deckScroll?: number;
  artistQuery?: string;
}
function historyLocation(): HistoryLocation | null {
  if (new URLSearchParams(location.search).get("tab") !== "history")
    return null;
  const state = history.state as { digHistory?: HistoryLocation } | null;
  return state?.digHistory ?? null;
}
function RecentSearches({
  source,
  play,
  search,
  sidebarTarget,
  inlineControls,
  onSelect,
  onPerson,
  returnState,
  onStateChange,
  active,
  disabled,
}: {
  source: string;
  play: (track: Track, tracks: Track[]) => void;
  search: string;
  sidebarTarget: HTMLElement | null;
  inlineControls: boolean;
  onSelect: () => void;
  onPerson: (id: number) => void;
  returnState: HistoryLocation | null;
  onStateChange: (state: HistoryLocation) => HistoryLocation;
  active: boolean;
  disabled: boolean;
}) {
  const digSelection = useDigSelection(source, active);
  const restored = useRef(
    returnState?.source === source && returnState.search === search
      ? returnState
      : null,
  ).current;
  const [selected, setSelected] = useState<number | string | null>(
    restored?.selected ?? null,
  );
  const [open, setOpen] = useState(restored?.sheetOpen ?? false);
  const [sections, setSections] = useState(
    restored?.sections ?? ["Sets checked", "Recommended tracks"],
  );
  function setSheetOpen(value: boolean) {
    setOpen(value);
    const saved = historyLocation();
    if (saved) {
      history.replaceState(
        { ...history.state, digHistory: { ...saved, sheetOpen: value } },
        "",
        location.href,
      );
    }
  }
  const portraits = useQuery<Record<number, Person>>({
    queryKey: ["artwork-people"],
    enabled: false,
    initialData: {},
  });
  const query = useInfiniteQuery({
    queryKey: ["search-history", source, search],
    initialPageParam: 0,
    getNextPageParam: (
      page: Page<HistoryPerson>,
      pages: Page<HistoryPerson>[],
    ) => {
      const offset = pages.reduce(
        (count, item) => count + item.items.length,
        0,
      );
      return page.items.length && offset < page.total ? offset : undefined;
    },
    queryFn: ({ pageParam }) =>
      api<Page<HistoryPerson>>(
        `/api/people/history?${new URLSearchParams({ source, search, limit: "30", offset: String(pageParam) })}`,
      ),
  });
  const more = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const focused = useRef(false);
  const restoredScroll = useRef(false);
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  useEffect(() => {
    const sentinel = more.current;
    if (!active || !sentinel || !hasNextPage || isFetching || isError) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          observer.disconnect();
          void fetchNextPage();
        }
      },
      { root: sentinel.closest("main"), rootMargin: "0px 0px 400px 0px" },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [active, hasNextPage, isFetching, isError, fetchNextPage]);
  const people =
    query.data?.pages
      .flatMap((page) => page.items)
      .map((person) =>
        person.person_id != null && portraits.data[person.person_id]
          ? { ...person, artwork: portraits.data[person.person_id].artwork }
          : person,
      ) || [];
  function historySelection() {
    const restoring = restored?.source === source && restored.search === search;
    const pagesReady =
      !restoring ||
      (query.data?.pages.length ?? 0) >= restored.pages ||
      !hasNextPage;
    const person =
      people.find((person) => (person.person_id ?? person.name) === selected) ??
      (pagesReady ? people[0] : undefined);
    return { restoring, pagesReady, person };
  }
  const { restoring, pagesReady, person } = historySelection();
  useEffect(() => {
    if (active && !pagesReady && hasNextPage && !isFetching && !isError)
      void fetchNextPage();
  }, [active, pagesReady, hasNextPage, isFetching, isError, fetchNextPage]);
  useLayoutEffect(() => {
    if (!active || !pagesReady || !person || !list.current) return;
    // The desktop sidebar must be mounted before restoring scroll: its width can
    // change the history grid from two columns to one.
    if (!inlineControls && !sidebarTarget) return;
    const main = list.current.closest("main");
    const finish = () => {
      if (!focused.current) {
        focused.current = true;
        if (!(inlineControls && open)) {
          list.current
            ?.querySelector<HTMLButtonElement>(
              '.dig-history-select[aria-pressed="true"]',
            )
            ?.focus({ preventScroll: true });
        }
      }
      onStateChange(currentState(person));
    };
    if (!restoredScroll.current && main) {
      const frame = requestAnimationFrame(() => {
        main.scrollTop = restoring ? (restored?.scrollTop ?? 0) : 0;
        restoredScroll.current = true;
        finish();
      });
      return () => cancelAnimationFrame(frame);
    }
    finish();
  });
  useEffect(() => {
    if (!active || !pagesReady || !person) return;
    const main = list.current?.closest("main");
    const save = () => {
      if (restoredScroll.current) onStateChange(currentState(person));
    };
    main?.addEventListener("scroll", save, { passive: true });
    window.addEventListener("pagehide", save);
    return () => {
      main?.removeEventListener("scroll", save);
      window.removeEventListener("pagehide", save);
    };
  });
  function currentState(person: HistoryPerson): HistoryLocation {
    return {
      source,
      search,
      selected: person.person_id ?? person.name,
      scrollTop: list.current?.closest("main")?.scrollTop ?? 0,
      pages: query.data?.pages.length ?? 1,
      sheetOpen: inlineControls && open,
      sections,
    };
  }
  function openPerson(id: number) {
    if (person) {
      const state = onStateChange(currentState(person));
      history.replaceState(
        { ...history.state, digHistory: state },
        "",
        location.href,
      );
    }
    onPerson(id);
  }
  function historyDetails() {
    const details = person ? (
      <TrackTransition trackId={person.person_id ?? people.indexOf(person)}>
        <HistoryDetail
          person={person}
          play={play}
          onPerson={openPerson}
          sections={sections}
          onSectionsChange={setSections}
        />
      </TrackTransition>
    ) : (
      <p className="dig-history-prompt text-sm text-muted-foreground">
        Select an artist to see the sets checked and recommendations from their
        last completed dig.
      </p>
    );
    return { details };
  }
  const { details } = historyDetails();
  if (query.isPending)
    return (
      <div className="dig-history">
        <Loading text="Loading dig history…">
          <DigCardsSkeleton history />
        </Loading>
      </div>
    );
  if (query.error && !query.data)
    return (
      <div className="dig-history">
        <Failure error={query.error} retry={() => void query.refetch()} />
      </div>
    );
  const renderSearchHistory = () => (
    <div className="dig-history">
      <DigSelectionError selection={digSelection} />
      <div ref={list} className="dig-history-list">
        {people.map((entry) => (
          <HistoryEntry
            key={entry.name}
            person={entry}
            selection={digSelection}
            disabled={disabled}
            selected={entry.name === person?.name}
            onPerson={openPerson}
            onSelect={() => {
              restoredScroll.current = true;
              if (
                (entry.person_id ?? entry.name) !==
                (person?.person_id ?? person?.name)
              )
                setSections(["Sets checked", "Recommended tracks"]);
              setSelected(entry.person_id ?? entry.name);
              setOpen(true);
              onSelect();
            }}
          />
        ))}
      </div>
      {inlineControls ? (
        <Sheet open={open && !!person} onOpenChange={setSheetOpen}>
          <SheetContent
            side="bottom"
            className="dig-history-sheet h-[94dvh] rounded-t-2xl"
            showCloseButton={false}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              document
                .querySelector<HTMLButtonElement>(
                  '.dig-history-select[aria-pressed="true"]',
                )
                ?.focus({ preventScroll: true });
            }}
          >
            <div className="flex items-center justify-between border-b px-5 py-3">
              <SheetTitle>Last dig</SheetTitle>
              <Button variant="ghost" onClick={() => setSheetOpen(false)}>
                Back to history
              </Button>
            </div>
            <SheetDescription className="sr-only">
              Sets checked and recommended tracks from this artist’s last
              completed dig
            </SheetDescription>
            <div className="min-h-0 flex-1 overflow-y-auto">{details}</div>
          </SheetContent>
        </Sheet>
      ) : (
        sidebarTarget && createPortal(details, sidebarTarget)
      )}
      {!query.data.pages[0].items.length && (
        <p className="dig-empty">No completed digs found.</p>
      )}
      {query.error && (
        <Failure
          error={query.error}
          retry={() =>
            void (query.isFetchNextPageError
              ? fetchNextPage()
              : query.refetch())
          }
        />
      )}
      {hasNextPage && (
        <div
          ref={more}
          className="py-3"
          role="status"
          aria-label="Loading more history"
        >
          {query.isFetchingNextPage && !query.error && (
            <p className="text-sm text-muted-foreground">
              Loading more history…
            </p>
          )}
        </div>
      )}
    </div>
  );
  return renderSearchHistory();
}
export function Dig({
  sidebarTarget,
  inlineControls,
  openActivity,
  preset,
  play,
  onPresetConsumed,
  onHistorySelect,
  onPerson,
}: {
  sidebarTarget: HTMLElement | null;
  inlineControls: boolean;
  openActivity: () => void;
  preset?: string[];
  play: (track: Track, tracks: Track[]) => void;
  onPresetConsumed: () => void;
  onHistorySelect: () => void;
  onPerson: (id: number) => void;
}) {
  const historyState = useRef(historyLocation());
  function restoredDraft() {
    const saved = historyState.current;
    return {
      deckScroll: saved?.deckScroll ?? 0,
      search: saved?.search ?? "",
      artistQuery: saved?.artistQuery ?? "",
    };
  }
  const defaults = restoredDraft();
  const deckScroll = useRef(defaults.deckScroll);
  const deckRestored = useRef(false);
  const [source, setSource] = useDigSource();
  const [tab, setActiveTab] = useState(() =>
    new URLSearchParams(location.search).get("tab") === "history"
      ? "history"
      : "next",
  );
  const commitTab = useScreenTransition(tab, setActiveTab);
  const requestedTab = useRef(tab);
  useLayoutEffect(() => {
    // The outgoing tab can render again while React prepares an animated transition.
    // Only reset restoration once History has actually committed.
    if (tab !== "next") deckRestored.current = false;
  }, [tab]);
  function setTab(value: string) {
    if (value === requestedTab.current) return;
    requestedTab.current = value;
    const main = document
      .querySelector<HTMLElement>('#workspace[data-view="dig"]')
      ?.closest("main");
    if (
      tab === "history" &&
      historyState.current &&
      main?.querySelector(".dig-history-list")
    ) {
      historyState.current = {
        ...historyState.current,
        scrollTop: main?.scrollTop ?? historyState.current.scrollTop,
      };
    } else if (tab === "next") {
      deckScroll.current = main?.scrollTop ?? 0;
    }
    if (tab === "next" && finished) void nextDig();
    commitTab(value);
    const params = new URLSearchParams(location.search);
    if (params.get("view") && params.get("view") !== "dig") return;
    if (value === "history") params.set("tab", value);
    else params.delete("tab");
    history.replaceState(history.state, "", `?${params}`);
  }
  const [text, setText] = useState(defaults.search);
  const [artistQuery, setArtistQuery] = useState(defaults.artistQuery);
  const search = useDebounced(text.trim());
  const [pending, setPending] = useState<Set<number>>(new Set());
  const [preparing, setPreparing] = useState(false);
  const [prepareError, setPrepareError] = useState<Error | null>(null);
  const [adding, setAdding] = useState(0);
  const initialised = useRef(new Set<string>());
  const selectorList = useRef<HTMLDivElement>(null);
  const addedPerson = useRef<number | null>(null);
  const departures = useRef(new Map<number, Animation>());
  const movements = useRef(new Set<Animation>());
  useEffect(() => {
    const active = departures.current;
    const moving = movements.current;
    return () => {
      active.forEach((animation) => animation.cancel());
      moving.forEach((animation) => animation.cancel());
    };
  }, []);
  const presets = useRef("");
  const { busy, run, start, restore, error: runError } = useRuns();
  const initialCompletedRun = useRef(run?.status === "done" ? run.id : null);
  const [activeDraft, setActiveDraft] = useState<PreparedDig | null>(null);
  const [finished, setFinished] = useState<Run | null>(null);
  const finishTransition = useScreenTransition(finished, setFinished);
  const [sections, setSections] = useState(["Recommended tracks"]);
  const [resetting, setResetting] = useState(false);
  const resetPending = useRef(false);
  const resetState = useCallback((value: boolean) => {
    setResetting(value);
    if (value) {
      setFinished(null);
      setActiveDraft(null);
      setArtistQuery("");
      setSections(["Recommended tracks"]);
    }
  }, []);
  const resetTransition = useScreenTransition(resetting, resetState);
  useLayoutEffect(() => {
    if (!resetting) return;
    deckScroll.current = 0;
    const main = tab === "next" ? selectorList.current?.closest("main") : null;
    if (main) main.scrollTop = 0;
    deckRestored.current = !!main;
  }, [resetting, tab]);
  const foregroundBusy = busy && run?.kind !== "digs-prepare";
  const key = ["dig", source];
  const query = useQuery({
    queryKey: key,
    queryFn: () =>
      api<PreparedDig>(
        `/api/digs?${new URLSearchParams(source ? { source } : {})}`,
      ),
    refetchInterval: (query) =>
      pending.size || adding
        ? false
        : query.state.data?.pending || query.state.data?.busy
          ? 1000
          : false,
    staleTime: 0,
  });
  const data = activeDraft ?? query.data;
  const {
    source: draftSource,
    exists: draftExists,
    imported: draftImported,
    locked: draftLocked,
    busy: draftBusy,
  } = data ?? {};
  useEffect(() => {
    if (
      !activeDraft &&
      query.data &&
      run?.status === "running" &&
      ["sync", "digs-start"].includes(run.kind) &&
      (!run.params?.source || run.params.source === query.data.source)
    )
      setActiveDraft(query.data);
  }, [activeDraft, query.data, run]);
  useEffect(() => {
    if (
      activeDraft &&
      run?.status === "done" &&
      ["sync", "digs-start"].includes(run.kind) &&
      run.id !== initialCompletedRun.current &&
      !finished
    ) {
      setSections(["Recommended tracks"]);
      finishTransition(run);
    }
  }, [activeDraft, run, finished, finishTransition]);
  function includedSelectors() {
    const selected =
      data?.selectors.filter(
        (p) => p.included && !p.removed && (p.manual || p.in_batch !== false),
      ) || [];
    return { selected };
  }
  const { selected } = includedSelectors();
  const portraits = useQuery<Record<number, Person>>({
    queryKey: ["artwork-people"],
    enabled: false,
    initialData: {},
  });
  function deckPresentation() {
    const displayed = selected.filter(isOnDeck);
    const ready = selected.filter(
      (person) => person.status === "ready" && person.sets.length,
    );
    const setCount = new Set(
      ready.flatMap((person) => person.sets.map((set) => set.url)),
    ).size;
    const people = displayed.map((p) =>
      portraits.data[p.person_id]
        ? { ...p, artwork: portraits.data[p.person_id].artwork }
        : p,
    );
    const frozen =
      foregroundBusy || !!data?.imported || !!data?.locked || !!activeDraft;
    return { ready, setCount, people, frozen };
  }
  const { ready, setCount, people, frozen } = deckPresentation();
  useEffect(() => {
    if (tab !== "next" || addedPerson.current == null) return;
    const frame = requestAnimationFrame(() => {
      const card = selectorList.current?.querySelector<HTMLElement>(
        `[data-person-id="${addedPerson.current}"]`,
      );
      if (card) {
        card.scrollIntoView({ block: "nearest", behavior: "instant" });
        addedPerson.current = null;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [tab, people]);

  async function prepare(refresh = false) {
    if (data?.source || source) initialised.current.add(data?.source || source);
    setPreparing(true);
    setPrepareError(null);
    try {
      await queryClient.cancelQueries({ queryKey: ["dig"] });
      const next = await api<PreparedDig>(
        "/api/digs/prepare",
        json("POST", { source: data?.source || source || undefined, refresh }),
      );
      cacheDig(next);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) await restore();
      else setPrepareError(error as Error);
    } finally {
      setPreparing(false);
      void queryClient.invalidateQueries({ queryKey: ["dig"] });
    }
  }
  useEffect(() => {
    if (tab !== "next") {
      initialised.current.clear();
      return;
    }
    if (
      !!activeDraft ||
      preparing ||
      resetting ||
      !data?.source ||
      initialised.current.has(data.source) ||
      data.imported ||
      data.locked ||
      data.busy ||
      query.isFetching ||
      !query.isFetchedAfterMount ||
      foregroundBusy
    )
      return;
    initialised.current.add(data.source);
    const slots = data.selectors.filter(
      (person) =>
        person.included &&
        !person.removed &&
        !person.manual &&
        person.in_batch !== false &&
        !["empty", "deferred"].includes(person.status),
    ).length;
    if (data.exists && !data.pending && slots >= (data.target_count ?? 14))
      return;
    // Top up once per visit; polling must not retry blocked lookups or exhausted plans.
    void prepare();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    tab,
    activeDraft,
    preparing,
    resetting,
    draftSource,
    draftExists,
    draftImported,
    draftLocked,
    draftBusy,
    query.isFetching,
    query.isFetchedAfterMount,
    foregroundBusy,
  ]);
  useEffect(() => {
    if (foregroundBusy || data?.locked || (data?.busy && !data.pending)) {
      void restore();
    }
  }, [foregroundBusy, data?.locked, data?.busy, data?.pending, restore]);
  useEffect(() => {
    if (!people.length) return;
    void requestArtwork([], people);
    // Artwork requests are keyed by person identity; polling must not start repeated requests.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [people.map((p) => p.person_id).join(",")]);

  async function add(person: Person, refresh = false) {
    if (frozen) return false;
    setAdding((count) => count + 1);
    try {
      await queryClient.cancelQueries({ queryKey: ["dig"] });
      const next = await api<PreparedDig>(
        "/api/digs/selectors",
        json("POST", {
          name: person.name,
          source: data?.source,
          refresh,
          profile_url: profileUrl(person),
          artwork: person.artwork,
        }),
      );
      const saved = next.selectors.find(
        (item) =>
          personKey(item) === personKey(person) &&
          item.manual &&
          item.included &&
          !item.removed,
      );
      if (!saved)
        throw new Error("The artist was not added to New Dig. Try again.");
      addedPerson.current = saved.person_id;
      cacheDig(next);
      setTab("next");
      return true;
    } catch (error) {
      showErrorToast(error as Error, {
        title: `Couldn’t add ${person.name} to On Deck`,
      });
      return false;
    } finally {
      setAdding((count) => count - 1);
      void queryClient.invalidateQueries({ queryKey: ["dig"] });
    }
  }
  useEffect(() => {
    if (!data?.source || !preset?.length) return;
    const token = JSON.stringify([data.source, preset]);
    if (presets.current === token) return;
    presets.current = token;
    void (async () => {
      for (const name of preset) await add({ name });
      onPresetConsumed();
    })();
    // An explicit Artists -> Dig action is consumed once, rather than replayed on every poll.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.source, preset]);

  async function updateSelector(
    personId: number,
    action: "down" | "clear" | "remove",
  ) {
    if (!data?.source || pending.has(personId)) return;
    setPending((rows) => new Set(rows).add(personId));
    await queryClient.cancelQueries({ queryKey: ["dig"] });
    const previous = queryClient.getQueryData<PreparedDig>(key);
    if (previous)
      cacheDig({
        ...previous,
        selectors: previous.selectors.map((p) =>
          p.person_id === personId
            ? {
                ...p,
                verdict:
                  action === "remove"
                    ? p.verdict
                    : action === "clear"
                      ? null
                      : action,
                included: action === "clear",
                removed: action === "remove" || p.removed,
              }
            : p,
        ),
      });
    try {
      const next =
        action === "remove"
          ? await removeSelector(data.source, personId)
          : await saveSelectorReview(data.source, personId, action);
      cacheDig(next);
      void queryClient.invalidateQueries({ queryKey: ["people"] });
      void queryClient.invalidateQueries({ queryKey: ["plan"] });
      void queryClient.invalidateQueries({ queryKey: ["library"] });
    } catch (error) {
      if (previous) cacheDig(previous);
      showErrorToast(error as Error, { title: "Couldn’t update On Deck" });
    } finally {
      setPending((rows) => {
        const next = new Set(rows);
        next.delete(personId);
        return next;
      });
      void queryClient.invalidateQueries({ queryKey: ["dig"] });
    }
  }
  async function leave(personId: number, action: () => Promise<void>) {
    if (departures.current.has(personId)) return;
    const card = selectorList.current?.querySelector<HTMLElement>(
      `[data-person-id="${personId}"]`,
    );
    if (!card || matchMedia("(prefers-reduced-motion: reduce)").matches) {
      await action();
      return;
    }
    const style = getComputedStyle(card);
    const duration = style.getPropertyValue("--motion-panel").trim();
    const easing = style.getPropertyValue("--ease-standard").trim();
    const gap = getComputedStyle(selectorList.current!).rowGap;
    const grid =
      getComputedStyle(selectorList.current!).gridTemplateColumns.split(" ")
        .length > 1;
    const positions = new Map(
      Array.from(
        selectorList.current!.querySelectorAll<HTMLElement>(".dig-selector"),
      ).map((element) => [element, element.getBoundingClientRect()] as const),
    );
    const height = `${card.getBoundingClientRect().height}px`;
    const animation = card.animate(
      grid
        ? [
            { opacity: 1, transform: "translateX(0)" },
            { opacity: 0, transform: "translateX(-12px)" },
          ]
        : [
            {
              height,
              minHeight: height,
              paddingTop: style.paddingTop,
              paddingBottom: style.paddingBottom,
              marginBottom: "0px",
              opacity: 1,
              transform: "translateX(0)",
            },
            {
              height: "0px",
              minHeight: "0px",
              paddingTop: "0px",
              paddingBottom: "0px",
              marginBottom: `-${gap}`,
              opacity: 0,
              transform: "translateX(-12px)",
            },
          ],
      {
        duration: parseFloat(duration) * (duration.endsWith("ms") ? 1 : 1000),
        easing,
        fill: "forwards",
      },
    );
    animation.id = "dig-card-remove";
    departures.current.set(personId, animation);
    setPending((rows) => new Set(rows).add(personId));
    card.inert = true;
    let moved = false;
    let observer: MutationObserver | undefined;
    const moveCards = () => {
      if (
        selectorList.current &&
        !card.isConnected &&
        !moved &&
        !matchMedia("(prefers-reduced-motion: reduce)").matches
      ) {
        moved = true;
        observer?.disconnect();
        for (const [element, previous] of positions) {
          if (!element.isConnected || element === card || element.inert)
            continue;
          const current = element.getBoundingClientRect();
          const x = previous.x - current.x;
          const y = previous.y - current.y;
          if (Math.abs(x) < 1 && Math.abs(y) < 1) continue;
          const movement = element.animate(
            [
              { transform: `translate(${x}px, ${y}px)` },
              { transform: "translate(0, 0)" },
            ],
            {
              duration:
                parseFloat(duration) * (duration.endsWith("ms") ? 1 : 1000),
              easing,
            },
          );
          movement.id = "dig-card-move";
          movements.current.add(movement);
          void movement.finished.then(
            () => movements.current.delete(movement),
            () => movements.current.delete(movement),
          );
        }
      }
    };
    try {
      // Cancellation on navigation still commits the requested action.
      await animation.finished.catch(() => {});
      if (grid && selectorList.current) {
        // Animate at the DOM commit so an optimistic removal cannot jump while
        // its HTTP response is still pending.
        observer = new MutationObserver(moveCards);
        observer.observe(selectorList.current, { childList: true });
      }
      await action();
      if (grid) {
        await new Promise(requestAnimationFrame);
        moveCards();
      }
    } finally {
      observer?.disconnect();
      animation.cancel();
      departures.current.delete(personId);
      card.inert = false;
      setPending((rows) => {
        const next = new Set(rows);
        next.delete(personId);
        return next;
      });
    }
  }
  if (query.isPending)
    return (
      <Loading text="Loading your next dig…">
        <div className="dig-editor dig-tabs">
          <WorkspaceHeader>
            <header className="dig-page-header">
              <h1 id="heading">{tab === "history" ? "History" : "On Deck"}</h1>
              <div className="dig-add">
                <Skeleton className="h-9 w-full" />
              </div>
              <div data-slot="tabs-list" className="flex gap-2">
                <Skeleton className="h-9 w-20" />
                <Skeleton className="h-9 w-20" />
              </div>
            </header>
          </WorkspaceHeader>
          <DigCardsSkeleton history={tab === "history"} />
        </div>
      </Loading>
    );
  if (query.error)
    return <Failure error={query.error} retry={() => void query.refetch()} />;
  if (!data?.sources.length)
    return <p>Connect a tracklist source in Settings to start a dig.</p>;
  async function nextDig() {
    if (resetPending.current) return;
    resetPending.current = true;
    initialCompletedRun.current = run?.id ?? null;
    resetTransition(true);
    try {
      await prepare();
    } finally {
      resetPending.current = false;
      resetTransition(false);
    }
  }
  function digProgressPanel(data: PreparedDig) {
    const progress = (run?.status !== "done" || finished || runError) && (
      <RunProgress
        digOnly
        openActivity={openActivity}
        snapshot={finished ?? undefined}
      />
    );
    const outcome = finished ? (
      <Accordion
        type="multiple"
        value={sections}
        onValueChange={setSections}
        className="dig-completion-sections"
      >
        <InspectorSection title="Dig progress">{progress}</InspectorSection>
        <HistoryRecommendations
          tracks={finished.result?.recommendations?.slice(0, 10) ?? null}
          play={play}
        />
      </Accordion>
    ) : (
      progress
    );
    const panelContent = (
      <TrackTransition trackId={finished ? finished.id : activeDraft ? -1 : 0}>
        <div className="dig-panel-content">
          {outcome}
          {finished && (
            <Button
              className="dig-next"
              variant="outline"
              disabled={resetting}
              onClick={() => void nextDig()}
            >
              Next Dig
            </Button>
          )}
        </div>
      </TrackTransition>
    );
    const renderStartDig = () => (
      <Button
        variant="outline"
        disabled={
          foregroundBusy ||
          !!data.locked ||
          !!adding ||
          !!pending.size ||
          !data.can_start
        }
        onClick={() => {
          setActiveDraft(data);
          void start("digs-start", { source: data.source });
        }}
      >
        {foregroundBusy || data.locked
          ? run && !["sync", "digs-start"].includes(run.kind)
            ? "Task in progress…"
            : "Digging…"
          : "Start dig"}
      </Button>
    );
    const controls = renderStartDig();
    return { controls, panelContent };
  }
  const { controls, panelContent } = digProgressPanel(data);
  const renderDigRun = () => (
    <div className="dig-run-panel">
      <header className="detail-heading dig-run-heading">
        <DigMural
          people={people}
          seed={`${data?.source}:${data?.created_at ?? ""}`}
        />
        <div className="detail-identity">
          <h2>New Dig</h2>
          <p className="text-sm text-muted-foreground">
            {finished
              ? "Explore the tracks found in this dig."
              : "Ready to explore your next tracks."}
          </p>
        </div>
      </header>
      <dl className="dig-run-counts">
        <div>
          <dt>Artists</dt>
          <dd>{ready.length}</dd>
        </div>
        <div>
          <dt>Sets</dt>
          <dd>{setCount}</dd>
        </div>
      </dl>
      {!finished && <div className="dig-panel-controls">{controls}</div>}
      {panelContent}
    </div>
  );
  const renderDigHeader = () => {
    const renderHistorySearch = () => (
      <div className="dig-history-search">
        <Search className="size-4 text-muted-foreground" aria-hidden="true" />
        <Input
          className="border-transparent bg-card shadow-none hover:bg-accent dark:bg-card dark:hover:bg-accent"
          type="search"
          aria-label="Search history"
          placeholder="Search history…"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </div>
    );
    return (
      <header className="dig-page-header">
        <h1 id="heading">{tab === "history" ? "History" : "On Deck"}</h1>
        {tab === "history" ? (
          renderHistorySearch()
        ) : (
          <SearchPeople
            selected={selected}
            add={add}
            disabled={frozen}
            text={artistQuery}
            onTextChange={setArtistQuery}
          />
        )}
        <TabsList aria-label="Dig views">
          <TabsTrigger value="next">On Deck</TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
        </TabsList>
      </header>
    );
  };
  const renderOnDeck = () => (
    <TabsContent value="next">
      {prepareError && (
        <Failure error={prepareError} retry={() => void prepare()} />
      )}
      <div
        ref={(node) => {
          selectorList.current = node;
          if (tab !== "next" || !node || deckRestored.current) return;
          const main = node.closest("main");
          if (main) {
            main.scrollTop = deckScroll.current;
            deckRestored.current = true;
          }
        }}
        className="dig-selectors dig-grid"
        aria-label="Artists in this dig"
      >
        {!resetting &&
          people.map((person) => {
            const renderSelectorSets = () => (
              <div className="dig-selector-sets">
                {["queued", "preparing"].includes(person.status) && (
                  <span className="dig-set-spinner" role="status">
                    <LoaderCircle
                      className="size-4 motion-safe:animate-spin"
                      aria-hidden="true"
                    />
                    <span className="sr-only">Loading sets…</span>
                  </span>
                )}
                {!!person.sets.length && (
                  <>
                    <p className="dig-sets-label">Sets found:</p>
                    <ul className="dig-found-sets">
                      {person.sets.map((set) => (
                        <li className="dig-prepared-set" key={set.url}>
                          <ExternalLink
                            className="dig-set-link"
                            href={set.url}
                            title={set.title}
                          >
                            {set.title}
                          </ExternalLink>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                {["failed", "blocked"].includes(person.status) && (
                  <Alert
                    variant="destructive"
                    role="status"
                    className="dig-selector-error"
                  >
                    <CircleAlert aria-hidden="true" />
                    <AlertTitle>
                      {person.status === "blocked"
                        ? "Source needs verification"
                        : "Couldn’t check this artist"}
                    </AlertTitle>
                    <AlertDescription title={person.error || undefined}>
                      <p>{sourceCheckMessage(person.status, person.error)}</p>
                      <div className="flex flex-wrap items-center gap-2">
                        {person.status === "blocked" &&
                          data?.verification_url && (
                            <ExternalLink href={data.verification_url}>
                              Restore access
                            </ExternalLink>
                          )}
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={frozen}
                          onClick={() => void add(person, true)}
                        >
                          Retry
                        </Button>
                      </div>
                    </AlertDescription>
                  </Alert>
                )}
                {!person.sets.length && person.status === "empty" && (
                  <div className="dig-selector-empty">
                    <p>No new sets</p>
                  </div>
                )}
                {!!person.genre_tags?.length && (
                  <ul
                    className="profile-genre-tags dig-selector-genres"
                    aria-label="Genres"
                  >
                    {person.genre_tags.map((genre) => (
                      <Badge key={genre} variant="secondary" asChild>
                        <li>{genre}</li>
                      </Badge>
                    ))}
                  </ul>
                )}
              </div>
            );
            const renderSelectorHeading = () => (
              <div className="dig-selector-heading">
                <strong>
                  <PersonLink
                    person={person}
                    onPerson={onPerson}
                    className="dig-person-name"
                  />
                </strong>
                <div className="review-actions flex shrink-0 gap-1">
                  <Button
                    variant="ghost"
                    size="icon"
                    className="dig-membership-toggle"
                    aria-label={`Remove ${person.name}`}
                    aria-pressed={!pending.has(person.person_id)}
                    tooltip="Remove from next dig"
                    disabled={frozen}
                    aria-disabled={pending.has(person.person_id)}
                    onClick={() =>
                      void leave(person.person_id, () =>
                        updateSelector(
                          person.person_id,
                          !person.sets.length && person.status === "empty"
                            ? "remove"
                            : "down",
                        ),
                      )
                    }
                  >
                    <Pickaxe className="size-4" />
                  </Button>
                </div>
              </div>
            );
            return (
              <Card
                role="article"
                className="dig-selector dig-person dig-person-card"
                key={person.person_id}
                data-person-id={person.person_id}
              >
                <Portrait
                  person={person}
                  className="dig-hero-image person-card-image"
                />
                {renderSelectorHeading()}
                {renderSelectorSets()}
              </Card>
            );
          })}
      </div>
      {resetting && (
        <Loading text="Preparing your next dig…">
          <DigCardsSkeleton />
        </Loading>
      )}
      {!people.length &&
        !data.pending &&
        !preparing &&
        !resetting &&
        !prepareError && (
          <p className="dig-empty">
            No new sets ready. Add an artist or DJ to search for sets.
          </p>
        )}
    </TabsContent>
  );
  const renderDigHistory = () => (
    <TabsContent value="history">
      <RecentSearches
        disabled={frozen || !!adding}
        source={data.source}
        search={search}
        play={play}
        sidebarTarget={sidebarTarget}
        inlineControls={inlineControls}
        onSelect={onHistorySelect}
        onPerson={onPerson}
        returnState={historyState.current}
        active={tab === "history"}
        onStateChange={(state) => {
          const saved = {
            ...state,
            deckScroll: deckScroll.current,
            artistQuery,
          };
          historyState.current = saved;
          if (new URLSearchParams(location.search).get("tab") === "history") {
            history.replaceState(
              { ...history.state, digHistory: saved },
              "",
              location.href,
            );
          }
          return saved;
        }}
      />
    </TabsContent>
  );
  const renderDigWorkspace = () => (
    <Tabs value={tab} onValueChange={setTab} className="dig-editor dig-tabs">
      <WorkspaceHeader>{renderDigHeader()}</WorkspaceHeader>
      {data.sources.length > 1 && (
        <Choice
          label="Search source"
          disabled={frozen || resetting}
          value={data.source}
          options={data.sources.map((s) => [s.name, s.label])}
          onChange={setSource}
        />
      )}
      {renderOnDeck()}
      {renderDigHistory()}
      {inlineControls ? (
        <footer className="dig-footer">
          {!finished && controls}
          {panelContent}
        </footer>
      ) : (
        tab === "next" &&
        sidebarTarget &&
        createPortal(renderDigRun(), sidebarTarget)
      )}
    </Tabs>
  );
  return renderDigWorkspace();
}

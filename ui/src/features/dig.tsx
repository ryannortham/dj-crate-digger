import {
  ScreenHeading,
  ScreenTabs,
  SearchField,
  MobilePanel,
} from "@/components/screen";
import { FieldActionButton } from "@/components/field-action-button";
import { InputGroupAddon } from "@/components/ui/input-group";
import { useMobile } from "@/hooks/use-mobile";
import type { useDigVisit } from "@/hooks/use-dig-visit";
import { SetLink } from "@/components/set-link";
import { PhoneTrackRow } from "@/components/library-track-row";
import { useOpenTrack } from "@/components/workspace-panel";
import {
  pushTab,
  usePhoneLayer,
  useTabBack,
} from "@/hooks/use-phone-navigation";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import { EmptyState, RetryState } from "@/components/empty-state";
import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert";
import { showErrorToast } from "@/components/error-toast";
import { GenreTag } from "@/components/genre-tag";
import { GenreTagItems } from "@/components/artist-genre-tags";
import "./compact-people.css";
import { WorkspaceHeader } from "@/components/workspace-panel";
import { Skeleton } from "@/components/ui/skeleton";
import { LoadingTransition } from "@/components/loading-transition";
import {
  type ComponentProps,
  type ReactNode,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  ChevronRight,
  ArrowUpRight,
  RotateCw,
  Search,
  X,
  CircleAlert,
  Ellipsis,
  ThumbsUp,
  SkipForward,
  ThumbsDown,
  Pickaxe,
  LoaderCircle,
} from "lucide-react";
import { api, ApiError, json, queryClient } from "@/lib/api";
import { prefetchProfile } from "@/lib/people";
import { isDigRun, isForegroundRun } from "@/lib/runs";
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
  DigSelector,
  HistoryPerson,
  Page,
  Person,
  PreparedDig,
  Run,
  Track,
  Verdict,
} from "@/lib/types";
import { ArtistSearch } from "@/components/artist-search";
import {
  type ArtistFilterChip,
  ArtistDirectorySearch,
  ArtistFilters,
  useArtistFilters,
} from "./artist-filters";
import { useFilterWorkflow } from "@/hooks/use-filter-workflow";
import { FilterPanel } from "@/components/filters";
import {
  Collapsible,
  CollapsibleTrigger,
  CollapsibleContent,
} from "@/components/ui/collapsible";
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
import { MediaCard, type CardFact } from "@/components/media-card";
import { Progress } from "@/components/ui/progress";
import { Tabs, TabsContent, TabsTrigger } from "@/components/ui/tabs";
import { RunProgress, useRuns } from "./runs";
import {
  DigToggle,
  DigSelectionError,
  useDigSelection,
  useDigSource,
} from "./dig-toggle";
import { requestArtwork } from "./artwork-loader";
import { TrackPlaybackButton } from "./playback";

function digQuery(source = "") {
  return {
    queryKey: ["dig", source] as const,
    queryFn: () =>
      api<PreparedDig>(
        `/api/digs?${new URLSearchParams(source ? { source } : {})}`,
      ),
  };
}

export function prefetchDig(source?: string) {
  return queryClient.prefetchQuery(digQuery(source ?? ""));
}

function isDigging(run: Run | null, source?: string) {
  return (
    run?.status === "running" &&
    isDigRun(run.kind) &&
    (!run.params?.source || run.params.source === source)
  );
}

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
function PersonLink({
  person,
  onPerson,
  className,
  overlay = false,
}: {
  person: Pick<Person, "name" | "person_id">;
  onPerson: (id: number) => void;
  className?: string;
  overlay?: boolean;
}) {
  const { person_id: id, name } = person;
  if (id == null)
    return overlay ? null : <span className={className}>{name}</span>;
  return (
    <a
      className={className}
      href={`?view=people&person=${id}`}
      aria-label={overlay ? name : undefined}
      onPointerEnter={() => prefetchProfile(id)}
      onFocus={() => prefetchProfile(id)}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
          return;
        event.preventDefault();
        onPerson(id);
      }}
    >
      {!overlay && name}
    </a>
  );
}
function DigArtistSearch({
  mobile,
  open,
  onOpenChange,
  ...props
}: ComponentProps<typeof ArtistSearch> & {
  mobile: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  const content = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (open) content.current?.querySelector("input")?.focus();
  }, [open]);
  function toggle(next: boolean) {
    onOpenChange(next);
    if (!next) requestAnimationFrame(() => trigger.current?.focus());
  }
  if (!mobile) return <ArtistSearch {...props} />;
  return (
    <Collapsible className="dig-search" open={open} onOpenChange={toggle}>
      <CollapsibleTrigger asChild>
        <Button
          ref={trigger}
          variant="ghost"
          size="icon"
          aria-label="Search artists"
          disabled={props.disabled}
          className="size-11"
        >
          <Search className="size-5" />
        </Button>
      </CollapsibleTrigger>
      <CollapsibleContent
        ref={content}
        className="compact-dig-actions"
        onKeyDownCapture={(event) => {
          if (event.key !== "Escape" || event.nativeEvent.isComposing) return;
          // The first Escape dismisses the command list, preserving the query.
          if (
            !event.currentTarget.querySelector(
              '[cmdk-input][aria-expanded="true"]',
            )
          )
            toggle(false);
        }}
      >
        <CollapsibleTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            aria-label="Close search"
            className="size-11"
          >
            <ArrowLeft className="size-5" />
          </Button>
        </CollapsibleTrigger>
        <ArtistSearch
          {...props}
          inputVariant="plain"
          placeholder="Add artist"
          inputWrapper={(input, clear) => (
            <SearchField>
              {input}
              {props.text && (
                <InputGroupAddon
                  align="inline-end"
                  className="self-stretch py-0 pr-0 has-[>button]:mr-0"
                >
                  <FieldActionButton
                    aria-label="Clear search"
                    disabled={props.disabled}
                    onKeyDown={(event) => event.stopPropagation()}
                    onClick={clear}
                  >
                    <X />
                  </FieldActionButton>
                </InputGroupAddon>
              )}
            </SearchField>
          )}
        />
      </CollapsibleContent>
    </Collapsible>
  );
}

function VerificationNotice({
  data,
  blocked,
}: {
  data: PreparedDig;
  blocked: DigSelector[];
}) {
  const label =
    data.sources.find((item) => item.name === data.source)?.label ??
    data.source;
  const limited = blocked.some((person) =>
    /due to overuse/i.test(person.error ?? ""),
  );
  return (
    <div className="dig-verification" role="status">
      <div>
        <p className="font-semibold">
          {label}{" "}
          <span className={data.verification_url ? "sr-only" : undefined}>
            {limited ? "is limiting requests" : "needs verification"}
          </span>
        </p>
        <p className="text-muted-foreground">
          {blocked.length === 1
            ? "1 artist waiting"
            : `${blocked.length} artists waiting`}
        </p>
      </div>
      {data.verification_url && (
        <ExternalLink href={data.verification_url}>
          {limited ? "Restore access" : "Verify access"}{" "}
          <ArrowUpRight aria-hidden="true" />
        </ExternalLink>
      )}
    </div>
  );
}

function DeckStatus({ sets, status }: Pick<DigSelector, "sets" | "status">) {
  if (status === "failed")
    return <span role="status">Couldn’t check sets</span>;
  if (status === "queued" || status === "preparing")
    return <span>Finding sets…</span>;
  return <span>{sets.length === 1 ? "1 set" : `${sets.length} sets`}</span>;
}

function DeckArtist({
  person,
  expanded,
  onExpand,
  onPerson,
  frozen,
  pending,
  retry,
  remove,
}: {
  person: DigSelector;
  expanded: boolean;
  onExpand: (expanded: boolean) => void;
  onPerson: (id: number) => void;
  frozen: boolean;
  pending: boolean;
  retry: () => void;
  remove: (action: "remove" | "down") => void;
}) {
  const { name, status } = person;
  const problem = status === "failed" || status === "blocked";
  return (
    <Collapsible asChild open={!frozen && expanded} onOpenChange={onExpand}>
      <MediaCard
        layout="portrait"
        role="article"
        className="dig-selector"
        data-person-id={person.person_id}
        person={person}
        identity={<span className="dig-person-name">{person.name}</span>}
        selection={<PersonLink person={person} onPerson={onPerson} overlay />}
        summary={<DeckStatus sets={person.sets} status={status} />}
        actions={(tileClass) =>
          !frozen && (
            <>
              <CollapsibleTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-muted-foreground"
                  aria-label={`Options for ${name}`}
                >
                  <Ellipsis />
                </Button>
              </CollapsibleTrigger>
              <Button
                variant="ghost"
                size="icon"
                className={`dig-membership-toggle ${tileClass}`}
                aria-label={`Remove ${name} from this dig`}
                aria-pressed="true"
                tooltip="Remove from this dig"
                disabled={pending}
                onClick={() => remove("remove")}
              >
                <Pickaxe />
              </Button>
            </>
          )
        }
        footer={
          <CollapsibleContent className="deck-sets">
            {!frozen && (
              <div className="deck-actions">
                {problem && (
                  <Button
                    variant="ghost"
                    disabled={pending}
                    aria-label={`Retry ${name}`}
                    onClick={retry}
                  >
                    <RotateCw /> Retry
                  </Button>
                )}
                <Button
                  variant="ghost"
                  className="text-muted-foreground"
                  disabled={pending}
                  aria-label={`Dislike ${name}`}
                  onClick={() => remove("down")}
                >
                  <ThumbsDown /> Dislike for future digs
                </Button>
              </div>
            )}
          </CollapsibleContent>
        }
      />
    </Collapsible>
  );
}

function HistoryRecommendations({
  tracks,
  play,
}: {
  tracks: HistoryPerson["recommendations"];
  play: (track: Track, tracks: Track[]) => void;
}) {
  const inspect = useOpenTrack();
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
    <InspectorSection panel title="Recommended tracks">
      {tracks == null ? (
        <EmptyState compact>
          <p>Recommendations weren't recorded for this older dig.</p>
        </EmptyState>
      ) : !tracks.length ? (
        <EmptyState compact>
          <p>No recommendations from this dig.</p>
        </EmptyState>
      ) : (
        <ul className="dig-recommendations">
          {currentTracks!.map((track) => {
            if (inspect)
              return (
                <li key={track.track_id} className="dig-track">
                  <PhoneTrackRow
                    track={track}
                    play={() => play(track, currentTracks!)}
                    inspect={() => inspect(track, currentTracks!)}
                  />
                </li>
              );
            const Icon = track.verdict
              ? {
                  up: ThumbsUp,
                  down: ThumbsDown,
                  dismiss: SkipForward,
                }[track.verdict]
              : null;
            return (
              <MediaCard
                layout="compact"
                key={track.track_id}
                className="dig-track"
                identity={
                  <TrackPlaybackButton
                    track={track}
                    position={0}
                    artwork
                    onPlay={() => play(track, currentTracks!)}
                  >
                    <TrackTitle track={track} />
                  </TrackPlaybackButton>
                }
                actions={() =>
                  Icon && (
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
                  )
                }
                footer={
                  track.model_fit != null && (
                    <Progress
                      className="dig-model-fit"
                      value={track.model_fit * 100}
                      aria-label={`Assessment for ${track.title}`}
                    />
                  )
                }
              />
            );
          })}
        </ul>
      )}
    </InspectorSection>
  );
}
function historyFacts(person?: HistoryPerson): CardFact[] {
  const checked = person?.completed_at ?? person?.checked_at;
  return [
    {
      label: "Last dig",
      value: (
        <Hint content={dateLabel(checked)}>
          <time dateTime={checked}>{historyDate(checked)}</time>
        </Hint>
      ),
    },
    {
      label: "Sets checked",
      value: person
        ? (person.set_count ?? person.sets?.length ?? "Unavailable")
        : undefined,
    },
    { label: "Recommended", value: person?.recommendations?.length ?? 0 },
    ...(!person || new Date(person.waiting_until || "") > new Date()
      ? [
          {
            label: "Cooldown until",
            value: (
              <Hint content={dateLabel(person?.waiting_until)}>
                <time dateTime={person?.waiting_until}>
                  {historyDate(person?.waiting_until)}
                </time>
              </Hint>
            ),
          },
        ]
      : []),
  ];
}
function deckSkeleton() {
  return (
    <>
      <div className="space-y-2">
        {[0, 1, 2].map((row) => (
          <Skeleton key={row} className="h-4 w-4/5" />
        ))}
      </div>
      <ul className="profile-genre-tags dig-selector-genres" aria-hidden="true">
        {["w-12", "w-16", "w-10"].map((width, tag) => (
          <GenreTag key={tag} asChild>
            <li>
              <Skeleton className={`h-4 ${width}`} />
            </li>
          </GenreTag>
        ))}
      </ul>
    </>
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
  const mobile = useMobile();
  if (mobile) {
    const count = person.recommendations?.length;
    const checked = person.completed_at ?? person.checked_at;
    return (
      <MediaCard
        layout="portrait"
        role="article"
        className="dig-history-person"
        person={person}
        summary={
          <span className="portrait-card-facts">
            {count != null && (
              <span>
                {count} {count === 1 ? "track" : "tracks"}
              </span>
            )}
            <time dateTime={checked}>{historyDate(checked)}</time>
          </span>
        }
        selection={
          <button
            type="button"
            className="dig-history-select"
            aria-label={`View last dig for ${person.name}`}
            aria-pressed={selected}
            onClick={onSelect}
          />
        }
        actions={() => (
          <ChevronRight aria-hidden="true" className="portrait-card-chevron" />
        )}
      />
    );
  }
  return (
    <MediaCard
      layout="history"
      data-selected={selected}
      person={person}
      identity={
        <PersonLink
          person={person}
          onPerson={onPerson}
          className="dig-person-name"
        />
      }
      selection={
        <button
          type="button"
          className="dig-history-select"
          aria-pressed={selected}
          onClick={onSelect}
        >
          <span className="sr-only">View last dig for {person.name}</span>
        </button>
      }
      facts={historyFacts(person)}
      actions={(className) => (
        <DigToggle
          className={className}
          person={person}
          selection={selection}
          disabled={disabled}
        />
      )}
    />
  );
}
function DigCardsSkeleton({
  history = false,
  compact,
  count = 6,
}: {
  history?: boolean;
  compact: boolean;
  count?: number;
}) {
  return (
    <MobilePanel
      variant="stack"
      className={history ? "dig-history-list" : "dig-selectors dig-grid"}
    >
      {Array.from({ length: count }, (_, index) =>
        compact ? (
          <MediaCard
            key={index}
            layout="portrait"
            className={history ? undefined : "dig-selector"}
            loading
          />
        ) : (
          <MediaCard
            key={index}
            layout={history ? "history" : "deck"}
            loading
            facts={history ? historyFacts() : []}
            supplementary={{ content: null, skeleton: deckSkeleton() }}
          />
        ),
      )}
    </MobilePanel>
  );
}
function DigSidebarSkeleton({ history = false }: { history?: boolean }) {
  return (
    <Loading text={history ? "Loading dig details…" : "Loading new dig…"}>
      <div className={history ? "dig-history-detail" : "dig-run-panel"}>
        <div className={`detail-heading ${history ? "" : "dig-run-heading"}`}>
          <Skeleton className="hero-cover" />
          <div className="detail-identity space-y-2">
            <Skeleton className="h-6 w-32 max-w-full" />
            <Skeleton className="h-4 w-full" />
          </div>
        </div>
        {history ? (
          <div className="dig-history-content space-y-6" aria-hidden="true">
            {[0, 1].map((section) => (
              <div key={section} className="space-y-3">
                <Skeleton className="h-5 w-36" />
                {[0, 1, 2].map((row) => (
                  <Skeleton key={row} className="h-4 w-full" />
                ))}
              </div>
            ))}
          </div>
        ) : (
          <>
            <dl className="dig-run-counts" aria-hidden="true">
              {["Artists", "Sets"].map((label) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>
                    <Skeleton className="h-6 w-8" />
                  </dd>
                </div>
              ))}
            </dl>
            <div className="dig-panel-controls">
              <Skeleton className="h-9 w-full" />
            </div>
          </>
        )}
      </div>
    </Loading>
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
  const mobile = useMobile();
  return (
    <div className="dig-history-detail">
      <div className="detail-heading">
        <Portrait person={person} className="hero-cover" />
        <div className="detail-identity">
          <h2>
            <PersonLink person={person} onPerson={onPerson} />
          </h2>
          <p className="text-sm text-muted-foreground">
            {!mobile && "Last dig: "}
            {historyDate(person.completed_at ?? person.checked_at)}
          </p>
        </div>
      </div>
      <Accordion
        key={person.name}
        className="dig-history-content"
        data-mobile-panel="stack"
        type="multiple"
        value={sections}
        onValueChange={onSectionsChange}
      >
        <InspectorSection panel title="Sets checked" className="checked-sets">
          {person.sets == null ? (
            <EmptyState compact>
              <p>Set titles weren't saved for this older dig.</p>
            </EmptyState>
          ) : !person.sets.length ? (
            <EmptyState compact>
              <p>No new sets checked.</p>
            </EmptyState>
          ) : mobile ? (
            <ul className="profile-sets">
              {person.sets.map((item, index) => (
                <li key={index}>
                  <SetLink item={item} />
                </li>
              ))}
            </ul>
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
  selected: number | string | null;
  scrollTop: number;
  pages: number;
  sections?: string[];
  deckScroll?: number;
  expandedArtists?: number[];
  artistQuery?: string;
}
function historyLocation(): HistoryLocation | null {
  if (new URLSearchParams(location.search).get("tab") !== "history")
    return null;
  const state = history.state as { digHistory?: HistoryLocation } | null;
  return state?.digHistory ?? null;
}
function useTransitionedPhoneLayer(key: string) {
  const [layer, setLayer] = usePhoneLayer(key);
  const [committed, setCommitted] = useState(layer);
  const commit = useScreenTransition(committed, setCommitted);
  useEffect(() => {
    if (layer === committed) return;
    // Leave popstate/external-store commits before starting a ViewTransition.
    const frame = requestAnimationFrame(() => commit(layer));
    return () => cancelAnimationFrame(frame);
  }, [layer, committed, commit]);
  return [committed, setLayer] as const;
}

function RecentSearches({
  onEmpty,
  source,
  play,
  search,
  sidebarTarget,
  inlineControls,
  open,
  onSelect,
  onPerson,
  returnState,
  onStateChange,
  active,
  disabled,
}: {
  onEmpty: (empty: boolean) => void;
  source: string;
  play: (track: Track, tracks: Track[]) => void;
  search: string;
  sidebarTarget: HTMLElement | null;
  inlineControls: boolean;
  open: boolean;
  onSelect: () => void;
  onPerson: (id: number) => void;
  returnState: HistoryLocation | null;
  onStateChange: (state: HistoryLocation) => HistoryLocation;
  active: boolean;
  disabled: boolean;
}) {
  const digSelection = useDigSelection(source, active);
  function matchingHistory() {
    return returnState?.source === source && returnState.search === search
      ? returnState
      : null;
  }
  const restored = useRef(matchingHistory()).current;
  const [selected, setSelected] = useState<number | string | null>(
    restored?.selected ?? null,
  );
  const listScroll = useRef(restored?.scrollTop ?? 0);
  const showingDetail = useRef(false);
  const [sections, setSections] = useState(
    restored?.sections ??
      (inlineControls
        ? ["Recommended tracks"]
        : ["Sets checked", "Recommended tracks"]),
  );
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
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({
        source,
        limit: "30",
        offset: String(pageParam),
      });
      for (const filter of JSON.parse(search) as ArtistFilterChip[])
        params.append(filter.kind, filter.value);
      return api<Page<HistoryPerson>>(`/api/people/history?${params}`);
    },
  });
  const more = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const focused = useRef(false);
  const restoredScroll = useRef(false);
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  useInfiniteScroll(more, {
    enabled: active && !open,
    hasNextPage,
    isFetching,
    isError,
    onLoad: fetchNextPage,
  });
  const people =
    query.data?.pages
      .flatMap((page) => page.items)
      .map((person) =>
        person.person_id != null && portraits.data[person.person_id]
          ? { ...person, artwork: portraits.data[person.person_id].artwork }
          : person,
      ) || [];
  useLayoutEffect(() => {
    onEmpty(!query.isPending && !people.length);
    return () => onEmpty(false);
  }, [onEmpty, query.isPending, people.length]);
  function historySelection() {
    const restoring = restored?.source === source && restored.search === search;
    const pagesReady =
      !restoring ||
      (query.data?.pages.length ?? 0) >= restored.pages ||
      !hasNextPage;
    const person =
      people.find((person) => (person.person_id ?? person.name) === selected) ??
      (pagesReady ? people[0] : undefined);
    return { pagesReady, person };
  }
  const { pagesReady, person } = historySelection();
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
    if (open) {
      if (!showingDetail.current) {
        showingDetail.current = true;
        if (main) main.scrollTop = 0;
        main
          ?.querySelector<HTMLElement>(".dig-past")
          ?.focus({ preventScroll: true });
      }
      onStateChange(currentState(person));
      return;
    }
    if (showingDetail.current) {
      showingDetail.current = false;
      focused.current = false;
      restoredScroll.current = false;
    }
    const finish = () => {
      if (!focused.current) {
        focused.current = true;
        if (!document.activeElement?.matches("input")) {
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
        main.scrollTop = listScroll.current;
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
      // Only an explicit phone selection should take focus when the tab reopens.
      selected: inlineControls ? selected : (person.person_id ?? person.name),
      scrollTop: open
        ? listScroll.current
        : (list.current?.closest("main")?.scrollTop ?? 0),
      pages: query.data?.pages.length ?? 1,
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
    ) : null;
    return { details };
  }
  const { details } = historyDetails();
  if (!query.isPending && query.error && !query.data)
    return (
      <div className="dig-history">
        {query.error instanceof ApiError ? (
          <RetryState retry={() => void query.refetch()} />
        ) : (
          <Failure error={query.error} retry={() => void query.refetch()} />
        )}
      </div>
    );
  const renderSearchHistory = () => (
    <div className="dig-history">
      <LoadingTransition
        page
        cardCount={people.length}
        cardScope={search}
        loading={query.isPending}
        fallback={
          <Loading text="Loading dig history…">
            <DigCardsSkeleton history compact={inlineControls} />
          </Loading>
        }
      >
        <DigSelectionError selection={digSelection} />
        <div hidden={open}>
          <MobilePanel variant="stack" ref={list} className="dig-history-list">
            {people.map((entry) => (
              <HistoryEntry
                key={entry.name}
                person={entry}
                selection={digSelection}
                disabled={disabled}
                selected={
                  (!inlineControls || selected !== null) &&
                  entry.name === person?.name
                }
                onPerson={openPerson}
                onSelect={() => {
                  restoredScroll.current = true;
                  if (
                    (entry.person_id ?? entry.name) !==
                    (person?.person_id ?? person?.name)
                  )
                    setSections(
                      inlineControls
                        ? ["Recommended tracks"]
                        : ["Sets checked", "Recommended tracks"],
                    );
                  setSelected(entry.person_id ?? entry.name);
                  if (inlineControls) {
                    listScroll.current =
                      list.current?.closest("main")?.scrollTop ?? 0;
                  }
                  onSelect();
                }}
              />
            ))}
          </MobilePanel>
          {query.data && !query.data.pages[0].items.length && (
            <EmptyState>
              <p>
                {search === "[]"
                  ? "Your completed digs will appear here."
                  : "No digs match your filters."}
              </p>
            </EmptyState>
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
            <div ref={more} className="mt-3 min-h-px">
              {query.isFetchingNextPage && !query.error && (
                <div role="status" aria-label="Loading more history">
                  <span className="sr-only">Loading more history…</span>
                  <DigCardsSkeleton
                    history
                    compact={inlineControls}
                    count={2}
                  />
                </div>
              )}
            </div>
          )}
        </div>
        {inlineControls && open && person && (
          <section
            className="dig-past outline-none"
            tabIndex={-1}
            aria-label="Last dig"
          >
            {details}
          </section>
        )}
      </LoadingTransition>
      {!inlineControls &&
        active &&
        sidebarTarget &&
        createPortal(
          <LoadingTransition
            loading={query.isPending}
            page
            fallback={<DigSidebarSkeleton history />}
          >
            {details}
          </LoadingTransition>,
          sidebarTarget,
        )}
    </div>
  );
  return renderSearchHistory();
}
function historyDetailOpen(mobile: boolean, tab: string, lastDig?: string) {
  return mobile && tab === "history" && !!lastDig;
}
function previousDigId(run: Run | null, activeDraft: PreparedDig | null) {
  // A layout change may remount Dig just as the current batch finishes.
  return !activeDraft && run?.status === "done" ? run.id : null;
}
function useDeckPosition(
  inlineControls: boolean,
  finished: Run | null,
  digging: boolean,
  deckScroll: React.RefObject<number>,
  selectorList: React.RefObject<HTMLDivElement | null>,
) {
  const phase = finished ? "results" : digging ? "running" : "ready";
  useLayoutEffect(() => {
    if (!inlineControls || phase === "ready") return;
    deckScroll.current = 0;
    const main = selectorList.current?.closest("main");
    if (main) main.scrollTop = 0;
  }, [inlineControls, phase, deckScroll, selectorList]);
}

export function Dig({
  visit,
  onPanelHidden,
  sidebarTarget,
  inlineControls,
  openActivity,
  preset,
  play,
  onPresetConsumed,
  onHistorySelect,
  onPerson,
}: {
  visit: ReturnType<typeof useDigVisit>;
  onPanelHidden: (hidden: boolean) => void;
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
  useTabBack("dig", "next", (value) => setTab(value, true));
  useLayoutEffect(() => {
    // The outgoing tab can render again while React prepares an animated transition.
    // Only reset restoration once History has actually committed.
    if (tab !== "next") deckRestored.current = false;
  }, [tab]);
  function rememberTabScroll() {
    const main = document
      .querySelector<HTMLElement>('#workspace[data-view="dig"]')
      ?.closest("main");
    if (
      tab === "history" &&
      historyState.current &&
      main?.querySelector(".dig-history-list") &&
      !inHistoryDetail
    ) {
      historyState.current = {
        ...historyState.current,
        scrollTop: main?.scrollTop ?? historyState.current.scrollTop,
      };
    } else if (tab === "next") {
      deckScroll.current = main?.scrollTop ?? 0;
    }
  }
  function setTab(value: string, restoring = false) {
    if (value === requestedTab.current) return;
    requestedTab.current = value;
    rememberTabScroll();
    setSearchOpen(false);
    if (!restoring && !inlineControls && tab === "next" && finished)
      void nextDig();
    commitTab(value);
    if (restoring) return;
    const params = new URLSearchParams(location.search);
    if (params.get("view") && params.get("view") !== "dig") return;
    if (value === "history") params.set("tab", value);
    else params.delete("tab");
    pushTab(params);
  }
  const [historyFilters] = useArtistFilters("history");
  const {
    enabled: filtersOpen,
    setEnabled: setFiltersOpen,
    appliedFilters,
  } = useFilterWorkflow(historyFilters);
  const [lastDig, setLastDig] = useTransitionedPhoneLayer("lastDig");
  const inHistoryDetail = historyDetailOpen(inlineControls, tab, lastDig);
  const [artistQuery, setArtistQuery] = useState(defaults.artistQuery);
  const [searchOpen, setSearchOpen] = useState(false);
  const [expandedArtists, setExpandedArtists] = useState(
    () => historyState.current?.expandedArtists ?? [],
  );
  function expandArtist(id: number, expanded: boolean) {
    setExpandedArtists((ids) =>
      expanded ? [...ids, id] : ids.filter((other) => other !== id),
    );
  }
  const search = JSON.stringify(appliedFilters);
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
  const {
    activeDraft,
    setActiveDraft,
    finished,
    setFinished,
    sections,
    setSections,
    clear,
  } = visit;
  const initialCompletedRun = useRef(previousDigId(run, activeDraft));
  const finishTransition = useScreenTransition(finished, setFinished);
  const [resetting, setResetting] = useState(false);
  const resetPending = useRef(false);
  const resetState = useCallback(
    (value: boolean) => {
      setResetting(value);
      if (value) {
        clear();
        setArtistQuery("");
        setExpandedArtists([]);
      }
    },
    [clear],
  );
  const resetTransition = useScreenTransition(resetting, resetState);
  useLayoutEffect(() => {
    // A ready batch can resolve before React ever paints the loading state.
    // Reset the committed deck as well, before exposing the new controls.
    if (!resetPending.current || finished) return;
    deckScroll.current = 0;
    const main = tab === "next" ? selectorList.current?.closest("main") : null;
    if (main) main.scrollTop = 0;
    deckRestored.current = !!main;
    if (!resetting) resetPending.current = false;
  }, [finished, resetting, tab]);
  const foregroundBusy = busy && (!run || isForegroundRun(run.kind));
  const { queryKey: key, queryFn } = digQuery(source);
  const query = useQuery({
    queryKey: key,
    queryFn,
    refetchInterval: (query) =>
      pending.size || adding
        ? false
        : query.state.data?.pending || query.state.data?.busy
          ? 1000
          : false,
    staleTime: 0,
  });
  const data = activeDraft ?? query.data;
  const digging = isDigging(run, data?.source);
  useDeckPosition(inlineControls, finished, digging, deckScroll, selectorList);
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
      isDigRun(run.kind) &&
      (!run.params?.source || run.params.source === query.data.source)
    )
      setActiveDraft(query.data);
  }, [activeDraft, query.data, run, setActiveDraft]);
  useEffect(() => {
    if (!activeDraft || finished) return;
    if (
      run?.status === "done" &&
      isDigRun(run.kind) &&
      run.id !== initialCompletedRun.current
    ) {
      setSections(["Recommended tracks"]);
      finishTransition(run);
    } else if (!busy || (run && !isDigRun(run.kind))) {
      // Release the snapshot when the runner is idle without a newly completed
      // dig, or when a non-dig run occupies the runner.
      setActiveDraft(null);
    }
  }, [
    activeDraft,
    busy,
    run,
    finished,
    finishTransition,
    setActiveDraft,
    setSections,
  ]);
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
    const startLocked = foregroundBusy || !!data?.locked || !!activeDraft;
    // A committed import freezes the selection but can still allow a retry.
    const frozen = startLocked || !!data?.imported;
    const blocked = inlineControls
      ? people.filter((person) => person.status === "blocked")
      : [];
    return { ready, setCount, people, blocked, frozen, startLocked };
  }
  const { ready, setCount, people, blocked, frozen, startLocked } =
    deckPresentation();
  const [historyEmpty, setHistoryEmpty] = useState(false);
  function panelState() {
    const emptyDeck =
      !people.length &&
      !data?.pending &&
      !preparing &&
      !resetting &&
      !finished &&
      !startLocked &&
      !data?.can_start;
    const hidePanel =
      !query.isPending &&
      (!data?.sources.length || (tab === "history" ? historyEmpty : emptyDeck));
    return { emptyDeck, hidePanel };
  }
  const { emptyDeck, hidePanel } = panelState();
  useLayoutEffect(() => {
    onPanelHidden(hidePanel);
    return () => onPanelHidden(false);
  }, [hidePanel, onPanelHidden]);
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
        throw new Error(`Couldn’t add ${person.name} to On Deck. Try again.`);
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
      expandArtist(personId, false);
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
    const layout = getComputedStyle(selectorList.current!);
    const gap = layout.rowGap;
    // A flex stack retains the unresolved CSS grid track expression on mobile.
    const grid =
      layout.display === "grid" &&
      layout.gridTemplateColumns.split(" ").length > 1;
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
  function renderHeading() {
    if (!inlineControls)
      return <h1 id="heading">{tab === "history" ? "History" : "On Deck"}</h1>;
    return <ScreenHeading>New Dig</ScreenHeading>;
  }
  const heading = renderHeading();
  function renderLoadingHeader() {
    return (
      <header
        className={`dig-page-header ${inlineControls && tab === "history" ? "artist-directory-header" : ""}`}
      >
        {heading}
        {inlineControls && tab === "next" ? (
          <>
            <Skeleton className="dig-search size-11" />
            <Skeleton className="dig-batch-summary" />
          </>
        ) : (
          <Skeleton
            className={
              inlineControls
                ? "library-search-controls h-11 w-full"
                : "dig-add h-9 w-full"
            }
          />
        )}
        <ScreenTabs aria-label="Dig views">
          <TabsTrigger value="next">On Deck</TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
        </ScreenTabs>
      </header>
    );
  }
  function renderUnavailable(summary?: ReactNode) {
    return (
      <>
        <WorkspaceHeader>
          <header className="dig-page-header">
            {inlineControls ? heading : <h1 id="heading">New Dig</h1>}
            {inlineControls && !query.error && summary}
          </header>
        </WorkspaceHeader>
        {query.error ? (
          <RetryState retry={() => void query.refetch()} />
        ) : (
          <EmptyState title="No tracklist sources">
            {inlineControls && <p>Enable a tracklist source to find sets.</p>}
          </EmptyState>
        )}
      </>
    );
  }
  if (!query.isPending && !data) return renderUnavailable();
  async function nextDig() {
    if (resetPending.current) return;
    resetPending.current = true;
    initialCompletedRun.current = run?.id ?? null;
    resetTransition(true);
    try {
      await prepare();
    } finally {
      resetTransition(false);
    }
  }
  const renderNext = () => (
    <Button
      className="dig-next"
      variant={inlineControls ? "primary" : "outline"}
      disabled={resetting}
      onClick={() => void nextDig()}
    >
      Next Dig
    </Button>
  );
  const nextButton = renderNext();
  function digProgressPanel(data: PreparedDig) {
    const progress = (run?.status !== "done" || activeDraft || runError) && (
      <RunProgress
        digOnly
        openActivity={openActivity}
        snapshot={finished ?? undefined}
      />
    );
    const trace = (
      <InspectorSection panel title="Dig progress">
        {progress}
      </InspectorSection>
    );
    const outcome = finished ? (
      <Accordion
        type="multiple"
        value={sections}
        onValueChange={setSections}
        className="dig-completion-sections"
        data-mobile-panel="stack"
      >
        {!inlineControls && trace}
        <HistoryRecommendations
          tracks={finished.result?.recommendations?.slice(0, 10) ?? null}
          play={play}
        />
        {inlineControls && trace}
      </Accordion>
    ) : (
      progress
    );
    const panelContent = (
      <TrackTransition trackId={finished ? finished.id : activeDraft ? -1 : 0}>
        <div className="dig-panel-content">
          {outcome}
          {finished && !inlineControls && nextButton}
        </div>
      </TrackTransition>
    );
    const renderStartDig = () => (
      <Button
        variant={inlineControls ? "primary" : "outline"}
        className={inlineControls ? "dig-start" : undefined}
        aria-describedby={inlineControls ? "dig-set-count" : undefined}
        disabled={
          startLocked ||
          !!adding ||
          !!pending.size ||
          !data.sources.length ||
          !data.can_start
        }
        onClick={() => {
          setSearchOpen(false);
          setActiveDraft(data);
          void start("digs-start", { source: data.source });
        }}
      >
        {startLocked
          ? run && !isDigRun(run.kind)
            ? "Task in progress…"
            : "Digging…"
          : "Start dig"}
      </Button>
    );
    const controls = renderStartDig();
    return { controls, panelContent };
  }
  const counts = (
    <dl className="dig-run-counts" aria-label="Ready to dig">
      <div>
        <dt>{blocked.length ? "Ready" : "Artists"}</dt>
        <dd>{ready.length}</dd>
      </div>
      <div>
        <dt>Sets</dt>
        <dd>{setCount}</dd>
      </div>
    </dl>
  );
  const { controls, panelContent } = data
    ? digProgressPanel(data)
    : { controls: null, panelContent: null };
  const mural = data ? (
    <DigMural
      compact={inlineControls}
      people={people}
      seed={`${data.source}:${data.created_at ?? ""}`}
    />
  ) : null;
  const renderBatchSummary = () => {
    if (!inlineControls || tab !== "next" || finished || digging || activeDraft)
      return null;
    return (
      <section className="dig-batch-summary" aria-label="Dig summary">
        {mural}
        {counts}
        <span className="sr-only" id="dig-set-count">
          {setCount} {setCount === 1 ? "set" : "sets"}
        </span>
        {controls}
      </section>
    );
  };
  if (data && !data.sources.length)
    return renderUnavailable(renderBatchSummary());
  const renderDigRun = () => (
    <div className="dig-run-panel">
      <header className="detail-heading dig-run-heading">
        {mural}
        <div className="detail-identity">
          <h2>New Dig</h2>
          {finished && (
            <p className="text-sm text-muted-foreground">
              Explore the tracks found in this dig.
            </p>
          )}
        </div>
      </header>
      {counts}
      {!finished && <div className="dig-panel-controls">{controls}</div>}
      {panelContent}
    </div>
  );
  const renderDigHeader = (current: PreparedDig) => {
    const renderHistorySearch = () => (
      <>
        <ArtistDirectorySearch
          scope="history"
          source={current.source}
          filtersOpen={filtersOpen}
          onToggleFilters={() => setFiltersOpen(!filtersOpen)}
          onOpenFilters={() => setFiltersOpen(true)}
        />
        <FilterPanel id="history-filter-bar">
          <ArtistFilters scope="history" source={current.source} />
        </FilterPanel>
      </>
    );
    return (
      <Collapsible asChild open={filtersOpen} onOpenChange={setFiltersOpen}>
        <header
          className={`dig-page-header ${tab === "history" && !inHistoryDetail ? "artist-directory-header" : ""}`}
        >
          {inHistoryDetail ? (
            <ScreenHeading
              leading={
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Back to history"
                  onClick={() => setLastDig()}
                >
                  <ArrowLeft />
                </Button>
              }
            >
              Last dig
            </ScreenHeading>
          ) : (
            heading
          )}
          {tab === "history" ? (
            !inHistoryDetail && renderHistorySearch()
          ) : inlineControls && finished ? (
            <div className="compact-dig-actions">
              <span role="status">Dig complete</span>
              {nextButton}
            </div>
          ) : inlineControls && (digging || activeDraft) ? null : (
            <DigArtistSearch
              mobile={inlineControls}
              open={searchOpen}
              onOpenChange={setSearchOpen}
              optionLabel={(person) => `Add ${person.name} to this dig`}
              selected={selected}
              add={add}
              disabled={frozen}
              text={artistQuery}
              onTextChange={setArtistQuery}
            />
          )}
          {renderBatchSummary()}
          <ScreenTabs aria-label="Dig views">
            <TabsTrigger value="next">On Deck</TabsTrigger>
            <TabsTrigger value="history">History</TabsTrigger>
          </ScreenTabs>
        </header>
      </Collapsible>
    );
  };
  const renderOnDeckContent = (current: PreparedDig) => (
    <>
      {inlineControls && digging && !run?.progress?.stages.length && (
        <p role="status">Digging…</p>
      )}
      {inlineControls && panelContent}
      {prepareError &&
        (emptyDeck ? (
          <RetryState retry={() => void prepare()} />
        ) : (
          <Failure error={prepareError} retry={() => void prepare()} />
        ))}
      {!!blocked.length && (
        <VerificationNotice data={current} blocked={blocked} />
      )}
      {inlineControls && finished && people.length > 0 && (
        <h2 className="border-t pt-4 text-base font-semibold">
          Artists in this dig
        </h2>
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
        data-mobile-panel="stack"
        aria-label="Artists in this dig"
      >
        {!resetting &&
          people.map((person) => {
            const remove = (action: "remove" | "down") =>
              void leave(person.person_id, () =>
                updateSelector(person.person_id, action),
              );
            if (inlineControls)
              return (
                <DeckArtist
                  key={person.person_id}
                  person={person}
                  expanded={expandedArtists.includes(person.person_id)}
                  onExpand={(open) => expandArtist(person.person_id, open)}
                  onPerson={onPerson}
                  frozen={frozen}
                  pending={pending.has(person.person_id) || !!adding}
                  retry={() => void add(person, true)}
                  remove={remove}
                />
              );
            const renderSelectorSets = () => (
              <>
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
                    <AlertDescription>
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
                    <GenreTagItems genres={person.genre_tags} />
                  </ul>
                )}
              </>
            );
            return (
              <MediaCard
                layout="deck"
                role="article"
                key={person.person_id}
                data-person-id={person.person_id}
                person={person}
                identity={
                  <PersonLink
                    person={person}
                    onPerson={onPerson}
                    className="dig-person-name"
                  />
                }
                actions={() => (
                  <>
                    {!frozen && !!person.sets.length && (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="text-muted-foreground"
                        aria-label={`Dislike ${person.name}`}
                        tooltip="Dislike for future digs"
                        disabled={pending.has(person.person_id)}
                        onClick={() => remove("down")}
                      >
                        <ThumbsDown />
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="icon"
                      className="dig-membership-toggle"
                      aria-label={
                        digging
                          ? `Digging for ${person.name}`
                          : `Remove ${person.name}`
                      }
                      aria-busy={digging}
                      aria-pressed={!pending.has(person.person_id)}
                      tooltip="Remove from next dig"
                      disabled={frozen}
                      aria-disabled={pending.has(person.person_id)}
                      onClick={() => remove("remove")}
                    >
                      {digging ? (
                        <LoaderCircle
                          className="size-4 motion-safe:animate-spin"
                          aria-hidden="true"
                        />
                      ) : (
                        <Pickaxe className="size-4" />
                      )}
                    </Button>
                  </>
                )}
                supplementary={{
                  content: renderSelectorSets(),
                  skeleton: deckSkeleton(),
                }}
              />
            );
          })}
      </div>
      {resetting && (
        <Loading text="Preparing your next dig…">
          <DigCardsSkeleton compact={inlineControls} />
        </Loading>
      )}
      {emptyDeck && !prepareError && (
        <EmptyState title="No sets available">
          {inlineControls && !frozen && !searchOpen && (
            <Button
              variant="outline"
              className="min-h-11"
              onClick={() => setSearchOpen(true)}
            >
              <Search />
              Add artist
            </Button>
          )}
        </EmptyState>
      )}
    </>
  );
  const renderDigHistoryContent = (current: PreparedDig) => (
    <RecentSearches
      onEmpty={setHistoryEmpty}
      disabled={frozen || !!adding}
      source={current.source}
      search={search}
      play={play}
      sidebarTarget={sidebarTarget}
      inlineControls={inlineControls}
      open={inHistoryDetail}
      onSelect={() => {
        if (inlineControls) setLastDig("open");
        onHistorySelect();
      }}
      onPerson={onPerson}
      returnState={historyState.current}
      active={tab === "history"}
      onStateChange={(state) => {
        const saved = {
          ...state,
          deckScroll: deckScroll.current,
          expandedArtists,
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
  );
  const renderDigWorkspace = () => (
    <Tabs value={tab} onValueChange={setTab} className="dig-editor dig-tabs">
      <WorkspaceHeader>
        {query.isPending || !data
          ? renderLoadingHeader()
          : renderDigHeader(data)}
      </WorkspaceHeader>
      {data && data.sources.length > 1 && (
        <Choice
          label="Search source"
          disabled={frozen || resetting}
          value={data.source}
          options={data.sources.map((s) => [s.name, s.label])}
          onChange={(next) => {
            setExpandedArtists([]);
            setSource(next);
          }}
        />
      )}
      <TabsContent value="next">
        <LoadingTransition
          page
          cardCount={resetting ? 0 : people.length}
          cardScope={source}
          loading={query.isPending}
          fallback={
            <Loading text="Loading your next dig…">
              <DigCardsSkeleton compact={inlineControls} />
            </Loading>
          }
        >
          {data && renderOnDeckContent(data)}
        </LoadingTransition>
      </TabsContent>
      <TabsContent value="history">
        <LoadingTransition
          page
          loading={query.isPending}
          fallback={
            <Loading text="Loading your next dig…">
              <DigCardsSkeleton history compact={inlineControls} />
            </Loading>
          }
        >
          {data && renderDigHistoryContent(data)}
        </LoadingTransition>
      </TabsContent>
      {!inlineControls &&
        sidebarTarget &&
        (tab === "next" || query.isPending) &&
        createPortal(
          <LoadingTransition
            loading={query.isPending}
            page
            fallback={<DigSidebarSkeleton history={tab === "history"} />}
          >
            {data && tab === "next" ? renderDigRun() : null}
          </LoadingTransition>,
          sidebarTarget,
        )}
    </Tabs>
  );
  return renderDigWorkspace();
}

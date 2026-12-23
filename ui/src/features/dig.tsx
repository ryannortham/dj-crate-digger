import {
  ScreenHeading,
  ScreenTabs,
  SearchField,
  MobilePanel,
} from "@/components/screen";
import { FieldActionButton } from "@/components/field-action-button";
import {
  Choice as DeckOption,
  ChoiceGroup,
} from "@/components/ui/choice-group";
import { InputGroupAddon } from "@/components/ui/input-group";
import { useMobile } from "@/hooks/use-mobile";
import { useMedia } from "@/hooks/use-media";
import { milliseconds } from "@/components/card-entrance";
import type { useDigVisit } from "@/hooks/use-dig-visit";
import { DeckSets, SetsPanel } from "@/components/sets-panel";
import { TrackListPanel } from "@/components/track-list-panel";
import { ReviewIcon } from "@/components/feedback-actions";
import {
  pushTab,
  useTransitionedPhoneLayer,
  useTabBack,
} from "@/hooks/use-phone-navigation";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import { EmptyState, RetryState } from "@/components/empty-state";
import { showErrorToast } from "@/components/error-toast";
import { ArtistGenreTags } from "@/components/artist-genre-tags";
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
  X,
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
  saveSelectorReview,
} from "@/lib/digs";
import { dateLabel, labels } from "@/lib/format";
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
import { Collapsible } from "@/components/ui/collapsible";
import { Portrait } from "@/components/artwork";
import { DigMural } from "@/components/dig-mural";
import {
  ProgressCounts,
  ProgressHeading,
  ProgressSections,
} from "@/components/progress-panel";
import { Accordion } from "@/components/ui/accordion";
import { InspectorSection } from "@/components/inspector-section";
import { TrackTransition } from "@/components/track-transition";
import { useScreenTransition } from "@/components/screen-transition";
import {
  Choice,
  ExternalLink,
  Failure,
  ListLoading,
  Loading,
} from "@/components/shared";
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
  children,
}: {
  children?: ReactNode;
  person: Pick<Person, "name" | "person_id">;
  onPerson: (id: number) => void;
  className?: string;
  overlay?: boolean;
}) {
  const { person_id: id, name } = person;
  if (id == null)
    return overlay ? null : (
      <span className={className}>{children ?? name}</span>
    );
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
      {!overlay && (children ?? name)}
    </a>
  );
}
function DigArtistSearch({
  mobile,
  ...props
}: ComponentProps<typeof ArtistSearch> & { mobile: boolean }) {
  if (!mobile) return <ArtistSearch {...props} />;
  return (
    <div className="library-search-controls dig-search">
      <ArtistSearch
        {...props}
        inputVariant="plain"
        placeholder="Search artists…"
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
    </div>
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

function DeckDetails({
  person,
  verificationUrl,
}: {
  person: DigSelector;
  verificationUrl?: string | null;
}) {
  return (
    <>
      <div>
        {["queued", "preparing"].includes(person.status) && (
          <span className="dig-set-spinner" role="status">
            <LoaderCircle
              className="size-4 motion-safe:animate-spin"
              aria-hidden="true"
            />
            <span className="sr-only">Loading sets…</span>
          </span>
        )}
        {["failed", "blocked"].includes(person.status) && (
          <div className="dig-selector-error" role="status">
            {person.status === "blocked" && verificationUrl ? (
              <ExternalLink href={verificationUrl}>Restore access</ExternalLink>
            ) : (
              <span>
                {person.status === "blocked"
                  ? "Waiting for access"
                  : "Couldn’t check sets"}
              </span>
            )}
          </div>
        )}
        {!!person.sets.length && (
          <DeckSets items={person.sets} preview={person.status === "ready"} />
        )}
        {!person.sets.length && person.status === "empty" && (
          <div className="dig-selector-empty">
            <p>No new sets</p>
          </div>
        )}
      </div>
      {!!person.genre_tags?.length && (
        <div className="dig-selector-genres">
          <ArtistGenreTags genres={person.genre_tags} expandable />
        </div>
      )}
    </>
  );
}

// Pan only the label, keeping the link's tap target fixed. A fresh entry into
// the viewport replays the title, without a continuous loop across the deck.
function revealSetTitle(label: HTMLSpanElement | null) {
  if (!label || typeof label.animate !== "function") return;
  const link = label.parentElement!;
  let animations: Animation[] = [];
  const cancel = () => animations.forEach((animation) => animation.cancel());
  const resize = new ResizeObserver(() => {
    cancel();
    const distance = label.scrollWidth - label.clientWidth;
    if (distance <= 0) return;
    const style = getComputedStyle(label);
    const pause = 2 * milliseconds(style, "--motion-progress");
    if (!(pause > 0)) return;
    // Read at about 30px per second, hold the ending, then ease back faster.
    const travel = Math.max(pause, distance * 32);
    const duration = travel + pause + Math.max(pause / 2, travel / 4);
    const timing = { delay: pause, duration };
    const offset = [0, travel / duration, (travel + pause) / duration, 1];
    const easing = [
      "linear",
      "linear",
      style.getPropertyValue("--ease-standard").trim(),
    ];
    const end = `translateX(-${distance}px)`;
    const pan = label.animate(
      {
        transform: ["none", end, end, "none"],
        overflow: ["visible", "visible"],
        offset,
        easing,
      },
      timing,
    );
    pan.id = "deck-set-scroll";
    // Shift the fade towards the hidden text so both ends are readable at rest.
    const mask =
      "linear-gradient(to right, transparent, black 10px, black calc(100% - 10px), transparent)";
    const edges = link.animate(
      {
        maskImage: [mask, mask],
        maskSize: ["calc(100% + 10px) 100%", "calc(100% + 10px) 100%"],
        maskPosition: ["right", "left", "left", "right"],
        offset,
        easing,
      },
      timing,
    );
    animations = [pan, edges];
  });
  const visibility = new IntersectionObserver(
    ([entry]) => {
      if (entry.intersectionRatio >= 0.75) resize.observe(label);
      else {
        resize.disconnect();
        cancel();
      }
    },
    { threshold: 0.75 },
  );
  visibility.observe(link);
  return () => {
    visibility.disconnect();
    resize.disconnect();
    cancel();
  };
}

function DeckStatus({ person }: { person: DigSelector }) {
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  const { sets, status } = person;
  if (status === "blocked") return <span>Waiting for access</span>;
  if (status === "failed")
    return <span role="status">Couldn’t check sets</span>;
  if (status === "queued" || status === "preparing")
    return <span>Finding sets…</span>;
  if (!sets.length) return <span>No new sets</span>;

  const prefix = `${person.name} @ `;
  return sets.map(({ title, url }) => (
    <ExternalLink
      key={url}
      href={url}
      aria-label={title}
      title={title}
      className="deck-set-link overflow-clip"
    >
      <span
        key={title}
        ref={reduced ? undefined : revealSetTitle}
        className="block truncate"
      >
        {title.startsWith(prefix) ? title.slice(prefix.length) : title}
      </span>
    </ExternalLink>
  ));
}

function DeckChoice({
  person,
  pending,
  onChange,
}: {
  person: DigSelector;
  pending: boolean;
  onChange: (action: "down" | "clear") => void;
}) {
  const passed = person.verdict === "down";
  return (
    <ChoiceGroup
      className="deck-choice"
      orientation="vertical"
      aria-label={`Selection for ${person.name}`}
      value={passed ? "pass" : "dig"}
      aria-busy={pending}
      aria-disabled={pending}
      onValueChange={(value) => {
        if (!pending) onChange(value === "pass" ? "down" : "clear");
      }}
    >
      <DeckOption
        value="dig"
        aria-label={`Dig for ${person.name}`}
        tooltip={passed ? "Undo pass and restore DJ preference" : "Dig"}
      >
        <Pickaxe />
        <span>Dig</span>
      </DeckOption>
      <DeckOption
        value="pass"
        aria-label={`Pass on ${person.name}`}
        tooltip="Pass and lower DJ preference"
      >
        <ReviewIcon verdict="dismiss" />
        <span>Pass</span>
      </DeckOption>
    </ChoiceGroup>
  );
}

function HistoryRecommendations({
  tracks,
  play,
  previewRows,
  locationKey,
}: {
  tracks: HistoryPerson["recommendations"];
  previewRows?: number;
  locationKey?: string;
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
    <TrackListPanel
      variant="dig"
      title="Recommended tracks"
      tracks={currentTracks ?? []}
      total={currentTracks?.length}
      locationKey={locationKey}
      previewRows={previewRows}
      play={play}
      emptyMessage={
        tracks == null
          ? "Recommendations weren't recorded for this older dig."
          : "No recommendations from this dig."
      }
      card={(track) => ({
        actions: () =>
          track.verdict && (
            <Hint content={labels[track.verdict]}>
              <span
                className="dig-review"
                data-verdict={track.verdict}
                // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to tooltip text.
                tabIndex={0}
                role="img"
                aria-label={labels[track.verdict]}
              >
                <ReviewIcon verdict={track.verdict} />
              </span>
            </Hint>
          ),
        footer: track.model_fit != null && (
          <Progress
            className="dig-model-fit"
            value={track.model_fit * 100}
            aria-label={`Assessment for ${track.title}`}
          />
        ),
      })}
    />
  );
}
function historyFacts(person: HistoryPerson): CardFact[] {
  const checked = person.completed_at ?? person.checked_at;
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
      value:
        (person.set_count ?? person.sets?.length)?.toLocaleString("en-GB") ??
        "Unavailable",
    },
    {
      label: "Recommended",
      value: (person.recommendations?.length ?? 0).toLocaleString("en-GB"),
    },
    ...(new Date(person.waiting_until || "") > new Date()
      ? [
          {
            label: "Cooldown until",
            value: (
              <Hint content={dateLabel(person.waiting_until)}>
                <time dateTime={person.waiting_until}>
                  {historyDate(person.waiting_until)}
                </time>
              </Hint>
            ),
          },
        ]
      : []),
  ];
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
  const openLastDig = (
    <button
      type="button"
      className="dig-history-select"
      aria-label={`View last dig for ${person.name}`}
      aria-pressed={selected}
      onClick={(event) => {
        if (!mobile) event.currentTarget.scrollIntoView({ block: "nearest" });
        onSelect();
      }}
    />
  );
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
        selection={openLastDig}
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
      selection={openLastDig}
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
          <Accordion
            className="dig-history-content"
            type="multiple"
            defaultValue={["Sets checked", "Recommended tracks"]}
            inert
            aria-hidden="true"
          >
            <SetsPanel value="Sets checked" loading />
            <InspectorSection title="Recommended tracks">
              <ListLoading label="Loading recommended tracks" />
            </InspectorSection>
          </Accordion>
        ) : (
          <Skeleton className="h-6 w-32" />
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
  const checked = person.completed_at ?? person.checked_at;
  const locationKey = `last-dig-${person.person_id ?? person.name}-${checked}`;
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
            <time
              className={mobile ? undefined : "fact-value"}
              dateTime={checked ?? undefined}
            >
              {historyDate(checked)}
            </time>
          </p>
        </div>
      </div>
      <Accordion
        key={locationKey}
        className="dig-history-content"
        data-mobile-panel="stack"
        type="multiple"
        value={sections}
        onValueChange={onSectionsChange}
      >
        <SetsPanel
          value="Sets checked"
          locationKey={`${locationKey}-sets`}
          className="checked-sets"
          items={person.sets}
          total={person.set_count ?? person.sets?.length}
          emptyMessage={
            person.sets == null
              ? "Set titles weren't saved for this older dig."
              : "No new sets checked."
          }
        />
        <HistoryRecommendations
          locationKey={`${locationKey}-tracks`}
          previewRows={mobile ? undefined : 0}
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
  artistQuery?: string;
}
function historyLocation(): HistoryLocation | null {
  if (new URLSearchParams(location.search).get("tab") !== "history")
    return null;
  const state = history.state as { digHistory?: HistoryLocation } | null;
  return state?.digHistory ?? null;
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
    restored?.sections ?? ["Recommended tracks"],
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
        page={inlineControls}
        cardCount={people.length}
        cardScope={search}
        loading={query.isPending}
        fallback={
          <ListLoading label="Loading dig history…" visible={!inlineControls} />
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
                    setSections(["Recommended tracks"]);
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
                <ListLoading label="Loading more history" />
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
  const { passedHere, setPassedHere } = visit;
  useTabBack("dig", "next", (value) => setTab(value, true));
  useLayoutEffect(() => {
    // The outgoing tab can render again while React prepares an animated transition.
    // Only reset restoration once History has actually committed.
    if (tab !== "next") {
      deckRestored.current = false;
      setPassedHere(new Set());
    }
  }, [tab, setPassedHere]);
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
  const search = JSON.stringify(appliedFilters);
  const [pending, setPending] = useState<Set<number>>(new Set());
  const [preparing, setPreparing] = useState(false);
  const [prepareError, setPrepareError] = useState<Error | null>(null);
  const [adding, setAdding] = useState(0);
  const initialised = useRef(new Set<string>());
  const selectorList = useRef<HTMLDivElement>(null);
  const addedPerson = useRef<number | null>(null);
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
  const selected = data?.selectors.filter(isOnDeck) ?? [];
  const portraits = useQuery<Record<number, Person>>({
    queryKey: ["artwork-people"],
    enabled: false,
    initialData: {},
  });
  function deckPresentation() {
    const startLocked = foregroundBusy || !!data?.locked || !!activeDraft;
    // A committed import freezes the selection but can still allow a retry.
    const frozen = startLocked || !!data?.imported;
    // Keep only passes made during this visit visible for undo.
    const displayed = frozen
      ? selected
      : (data?.selectors.filter(
          (person) =>
            isOnDeck(person) ||
            (passedHere.has(person.person_id) &&
              !person.removed &&
              person.verdict === "down"),
        ) ?? []);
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
    const blocked = inlineControls
      ? selected.filter((person) => person.status === "blocked")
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

  async function reviewSelector(id: number, action: "down" | "clear") {
    if (!data?.source || frozen || pending.has(id)) return;
    if (action === "down") setPassedHere((ids) => new Set(ids).add(id));
    setPending((rows) => new Set(rows).add(id));
    try {
      await queryClient.cancelQueries({ queryKey: ["dig"] });
      cacheDig(await saveSelectorReview(data.source, id, action));
      void queryClient.invalidateQueries({ queryKey: ["people"] });
      void queryClient.invalidateQueries({ queryKey: ["plan"] });
      void queryClient.invalidateQueries({ queryKey: ["library"] });
    } catch (error) {
      showErrorToast(error as Error, { title: "Couldn’t update On Deck" });
    } finally {
      setPending((rows) => {
        const next = new Set(rows);
        next.delete(id);
        return next;
      });
      void queryClient.invalidateQueries({ queryKey: ["dig"] });
    }
  }
  function renderHeading() {
    if (!inlineControls)
      return <h1 id="heading">{tab === "history" ? "History" : "On Deck"}</h1>;
    return <ScreenHeading>New Dig</ScreenHeading>;
  }
  const heading = renderHeading();
  function renderLoadingControls() {
    return inlineControls && tab === "next" ? (
      <>
        <Skeleton className="library-search-controls dig-search h-11" />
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
      variant="primary"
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
    const outcome = finished ? (
      <ProgressSections
        title="Dig progress"
        value={sections}
        onValueChange={setSections}
        resultsFirst={inlineControls}
        results={
          <HistoryRecommendations
            tracks={finished.result?.recommendations?.slice(0, 10) ?? null}
            previewRows={0}
            play={play}
          />
        }
      >
        {progress}
      </ProgressSections>
    ) : (
      progress
    );
    const panelContent = (
      <TrackTransition trackId={finished ? finished.id : activeDraft ? -1 : 0}>
        <div className="dig-panel-content">{outcome}</div>
      </TrackTransition>
    );
    const renderStartDig = () => (
      <Button
        variant="primary"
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
    <ProgressCounts
      label="Ready to dig"
      items={[
        { label: blocked.length ? "Ready" : "Artists", value: ready.length },
        { label: "Sets", value: setCount },
      ]}
    />
  );
  const { controls, panelContent } = data
    ? digProgressPanel(data)
    : { controls: null, panelContent: null };
  const mural = data ? (
    <DigMural
      compact={inlineControls}
      people={people.filter(isOnDeck)}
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
  const genres = [
    ...new Set(ready.flatMap((person) => person.genre_tags ?? [])),
  ];
  const renderDigRun = () => (
    <div className="dig-run-panel">
      <ProgressHeading
        artwork={mural}
        title="New Dig"
        description={
          finished ? "Explore the tracks found in this dig." : undefined
        }
      />
      {!digging && !finished && genres.length > 0 && (
        <section className="space-y-2">
          <h3 className="font-semibold">Artist genres</h3>
          <ArtistGenreTags genres={genres} expandable />
        </section>
      )}
      {panelContent}
    </div>
  );
  const renderDigHeader = () => {
    const renderHistorySearch = (current: PreparedDig) => (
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
          {query.isPending || !data ? (
            renderLoadingControls()
          ) : tab === "history" ? (
            !inHistoryDetail && renderHistorySearch(data)
          ) : inlineControls && finished ? (
            <div className="compact-dig-actions">
              <span role="status">Dig complete</span>
              {nextButton}
            </div>
          ) : inlineControls && (digging || activeDraft) ? null : (
            <DigArtistSearch
              mobile={inlineControls}
              optionLabel={(person) => `Add ${person.name} to this dig`}
              selected={selected}
              add={add}
              disabled={frozen}
              text={artistQuery}
              onTextChange={setArtistQuery}
            />
          )}
          {!query.isPending && data && renderBatchSummary()}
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
        <h2 className="pt-4 text-base font-semibold">Artists in this dig</h2>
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
            const saving = pending.has(person.person_id) || !!adding;
            const actions = () =>
              !frozen && (
                <DeckChoice
                  person={person}
                  pending={saving}
                  onChange={(action) =>
                    void reviewSelector(person.person_id, action)
                  }
                />
              );
            if (inlineControls)
              return (
                <MediaCard
                  key={person.person_id}
                  layout="portrait"
                  role="article"
                  className="dig-selector"
                  data-person-id={person.person_id}
                  person={person}
                  identity={
                    <span className="dig-person-name">{person.name}</span>
                  }
                  selection={
                    <PersonLink person={person} onPerson={onPerson} overlay />
                  }
                  summary={<DeckStatus person={person} />}
                  actions={actions}
                />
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
                  >
                    <Hint content={person.name}>
                      <span className="relative z-2 block truncate">
                        {person.name}
                      </span>
                    </Hint>
                  </PersonLink>
                }
                actions={actions}
                supplementary={
                  <DeckDetails
                    person={person}
                    verificationUrl={data?.verification_url}
                  />
                }
              />
            );
          })}
      </div>
      {resetting && <ListLoading label="Preparing your next dig…" />}
      {emptyDeck && !prepareError && <EmptyState title="No sets available" />}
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
        {renderDigHeader()}
        {!inlineControls && tab === "next" && (
          <div className="batch-actions">
            {query.isPending ? (
              <Skeleton className="h-9 w-full" />
            ) : (
              <>
                <span>
                  {ready.length} {ready.length === 1 ? "artist" : "artists"} ·{" "}
                  {setCount} {setCount === 1 ? "set" : "sets"}
                </span>
                {finished ? nextButton : controls}
              </>
            )}
          </div>
        )}
      </WorkspaceHeader>
      {data && data.sources.length > 1 && (
        <Choice
          label="Search source"
          disabled={frozen || resetting}
          value={data.source}
          options={data.sources.map((s) => [s.name, s.label])}
          onChange={(value) => {
            setPassedHere(new Set());
            setSource(value);
          }}
        />
      )}
      <TabsContent value="next">
        <LoadingTransition
          page={inlineControls}
          cardCount={resetting ? 0 : people.length}
          cardScope={source}
          loading={query.isPending}
          fallback={
            <ListLoading
              label="Loading your next dig…"
              visible={!inlineControls}
            />
          }
        >
          {data && renderOnDeckContent(data)}
        </LoadingTransition>
      </TabsContent>
      <TabsContent value="history">
        <LoadingTransition
          page={inlineControls}
          loading={query.isPending}
          fallback={
            <ListLoading
              label="Loading dig history…"
              visible={!inlineControls}
            />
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

import { ArtistGenreTags, GenreTagItems } from "@/components/artist-genre-tags";
import { LoadingTransition } from "@/components/loading-transition";
import { MobileListRowSkeleton } from "@/components/mobile-list-row";
import { PhoneTrackRow } from "@/components/library-track-row";
import { useOpenTrack, WorkspaceHeader } from "@/components/workspace-panel";
import {
  useAppendStagger,
  useInfiniteScroll,
} from "@/hooks/use-infinite-scroll";
import { EmptyState, RetryState } from "@/components/empty-state";
import { useAlignedMediaCards } from "@/hooks/use-aligned-media-cards";
import {
  readLibraryLocation,
  saveLibraryLocation,
} from "@/lib/library-location";
import { GenreTag } from "@/components/genre-tag";
import { Hint } from "@/components/ui/tooltip";
import {
  ArtistAffinities,
  ArtistAffinitiesSkeleton,
} from "@/components/artist-affinities";
import { ProviderIcon } from "@/components/provider-icon";
import { requestArtwork } from "@/features/artwork-loader";
import { MediaCard, type CardFact } from "@/components/media-card";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import "./people-loading.css";
import "./compact-people.css";
import { useMobile } from "@/hooks/use-mobile";
import { TrackTitle } from "@/components/track-title";
import { ArrowLeft } from "lucide-react";
import {
  Accordion,
  AccordionItem,
  AccordionTrigger,
  AccordionContent,
} from "@/components/ui/accordion";
import { InspectorSection } from "@/components/inspector-section";
import { SetLink } from "@/components/set-link";
import {
  type CSSProperties,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  useInfiniteQuery,
  useIsFetching,
  useQuery,
  type InfiniteData,
} from "@tanstack/react-query";
import { api, queryClient } from "@/lib/api";
import { getProfile, prefetchProfile, profilePageSize } from "@/lib/people";
import { DigToggle, DigSelectionError, useDigSelection } from "./dig-toggle";
import { dateLabel, labels, safeUrl } from "@/lib/format";
import type {
  Appearance,
  Page,
  Person,
  PersonProfile,
  Role,
  Track,
} from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import {
  ScreenDialogContent,
  ScreenHeading,
  MobilePanel,
  useScreenDialog,
} from "@/components/screen";
import { ExternalLink, Failure } from "@/components/shared";
import { Portrait } from "@/components/artwork";
import { ReviewActions, type LibraryState } from "./library";
import { TrackPlaybackButton } from "./playback";
import { artistFilterParams, type ArtistFilterChip } from "./artist-filters";

type ProfileSection = "recommendations" | "collection" | "tracklists";
const profileSections = [
  ["recommendations", "Listen"],
  ["collection", "Collection"],
  ["tracklists", "Sets"],
] as const;
function GenreTagsSkeleton() {
  return (
    <ul className="profile-genre-tags" aria-hidden="true">
      {["w-10", "w-16", "w-8", "w-16"].map((width, index) => (
        <GenreTag key={index} asChild>
          <li>
            <Skeleton className={`h-4 ${width}`} />
          </li>
        </GenreTag>
      ))}
    </ul>
  );
}
function artistFacts(person?: Person): CardFact[] {
  return [
    { label: "Collection", value: person?.collection_tracks ?? 0 },
    { label: "Sets", value: person?.tracklists ?? 0 },
    { label: "Liked", value: person?.liked_tracks ?? 0 },
    ...(person
      ? (person.search_waits ?? []).map((wait) => ({
          label: "Cooldown until",
          className: "person-search",
          value: (
            <Hint
              content={`${wait.source}: ${new Date(wait.until).toLocaleDateString("en-GB")}`}
            >
              <time dateTime={wait.until}>
                {new Date(wait.until).toLocaleDateString("en-GB", {
                  day: "numeric",
                  month: "short",
                })}
              </time>
            </Hint>
          ),
        }))
      : [{ label: "Cooldown until" }]),
  ];
}
function artistSupplementary(person?: Person) {
  return {
    content: person && (
      <>
        <ArtistAffinities
          personId={person.person_id!}
          initial={person.affinities}
        />
        {!!person.genre_tags?.length && (
          <div className="person-genres">
            <span className="text-muted-foreground">Genres:</span>
            <ArtistGenreTags genres={person.genre_tags} />
          </div>
        )}
      </>
    ),
    skeleton: (
      <>
        <ArtistAffinitiesSkeleton />
        <div className="person-genres" aria-hidden="true">
          <Skeleton className="h-3 w-12" />
          <div className="person-genre-overflow">
            <GenreTagsSkeleton />
          </div>
        </div>
      </>
    ),
  };
}
function profileTrackFacts(
  section: "recommendations" | "collection",
  item?: Track,
) {
  const facts: CardFact[] =
    section === "recommendations"
      ? [
          {
            label: "Recommended",
            value: item?.recommended_at && (
              <time dateTime={item.recommended_at}>
                {dateLabel(item.recommended_at)}
              </time>
            ),
          },
          {
            label: "Reviewed",
            className: "profile-reviewed-date",
            value: item?.reviewed_at && (
              <time dateTime={item.reviewed_at}>
                {dateLabel(item.reviewed_at)}
              </time>
            ),
          },
        ]
      : [
          { label: "Plays", value: item?.play_count },
          {
            label: "Last played",
            value: item?.last_played && dateLabel(item.last_played),
          },
          {
            label: "Added",
            value: item?.date_added && dateLabel(item.date_added),
          },
        ];
  const metadata: CardFact[] = [
    {
      label: "Genre",
      value: item?.genre && (
        <ul className="profile-genre-tags" aria-label="Genre">
          <GenreTag asChild>
            <li>{item.genre}</li>
          </GenreTag>
        </ul>
      ),
    },
    { label: "BPM", value: item?.bpm || null },
    { label: "Key", value: item?.musical_key },
  ];
  const visible = (row: CardFact) =>
    !item || (row.value != null && row.value !== "");
  return { facts: facts.filter(visible), metadata: metadata.filter(visible) };
}
function CollectionCount({ total }: { total: number }) {
  return (
    <span>
      {total} {total === 1 ? "track" : "tracks"}
      <span className="sr-only"> in collection</span>
    </span>
  );
}

function PeopleSkeleton({
  count = 6,
  label = "Loading artists",
}: {
  count?: number;
  label?: string;
} = {}) {
  const compact = useMobile();
  return (
    <div role="status" aria-label={label} className="people-loading">
      <span className="sr-only">{label}…</span>
      <MobilePanel variant="stack" className="people-grid" aria-hidden="true">
        {Array.from({ length: count }, (_, index) => (
          <MediaCard
            layout={compact ? "portrait" : "artist"}
            className={compact ? "person-row" : undefined}
            key={index}
            loading
            facts={artistFacts()}
            supplementary={artistSupplementary()}
          />
        ))}
      </MobilePanel>
    </div>
  );
}
function ProfileSectionsSkeleton({
  compact,
  alignCards,
  label = "Loading artist sections",
}: {
  compact: boolean;
  alignCards?: (container: HTMLDivElement | null) => void;
  label?: string;
}) {
  if (compact)
    return (
      <MobilePanel
        variant="stack"
        role="status"
        aria-label={label}
        className="profile-sections"
      >
        <span className="sr-only">{label}…</span>
        {profileSections.map(([section]) => (
          <MobilePanel
            key={section}
            className="profile-section"
            aria-hidden="true"
          >
            <Skeleton className="h-5 w-32" />
            <MobileListRowSkeleton variant="cover" />
          </MobilePanel>
        ))}
      </MobilePanel>
    );
  return (
    <div
      role="status"
      aria-label={label}
      ref={alignCards}
      className="profile-sections"
    >
      <span className="sr-only">{label}…</span>
      {profileSections.map(([section]) => (
        <div
          key={section}
          className={`profile-section profile-section-${section}`}
          aria-hidden="true"
        >
          <div className="px-1 py-4">
            <Skeleton className="h-6 w-40" />
          </div>
          <div className="profile-rows">
            {[0, 1].map((row) =>
              section === "tracklists" ? (
                <Card key={row} className="profile-item-card">
                  <Skeleton className="h-4 w-2/3" />
                  <Skeleton className="h-3 w-1/3" />
                </Card>
              ) : (
                <MediaCard
                  key={row}
                  loading
                  layout={
                    section === "recommendations"
                      ? "recommendation"
                      : "collection"
                  }
                  {...profileTrackFacts(section)}
                />
              ),
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
function ProfileSkeleton({
  onBack,
  person,
}: {
  onBack: () => void;
  person?: Person;
}) {
  const alignCards = useAlignedMediaCards();
  const compact = useMobile();
  if (compact)
    return (
      <MobilePanel
        variant="stack"
        role="status"
        aria-label="Loading artist profile"
        className="profile-loading"
      >
        <MediaCard
          layout="portrait"
          loading={!person}
          person={person}
          identity={person && <h1 id="person-heading">{person.name}</h1>}
          summary={<Skeleton className="h-4 w-16" />}
          actions={(tile) => <Skeleton className={tile} />}
        />
        <MobilePanel className="profile-details" aria-hidden="true">
          <Skeleton className="h-4 w-20" />
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-3/4" />
        </MobilePanel>
        <MobilePanel className="profile-facts" aria-hidden="true">
          <Skeleton className="h-4 w-20" />
          <Skeleton className="h-11 w-full" />
        </MobilePanel>
        <MobilePanel className="profile-controls" aria-hidden="true">
          <Skeleton className="h-4 w-24" />
          <ArtistAffinitiesSkeleton />
        </MobilePanel>
        {profileSections.map(([section]) => (
          <MobilePanel
            key={section}
            className="profile-section"
            aria-hidden="true"
          >
            <Skeleton className="h-5 w-32" />
            <MobileListRowSkeleton variant="cover" />
          </MobilePanel>
        ))}
      </MobilePanel>
    );
  return (
    <>
      <header className="profile-heading profile-loading">
        <div className="profile-portrait">
          {person ? (
            <Portrait person={person} className="profile-hero-image" />
          ) : (
            <Skeleton className="profile-hero-image" />
          )}
          <Button
            variant="ghost"
            size="icon"
            className="profile-back"
            aria-label="Back"
            onClick={onBack}
          >
            <ArrowLeft />
          </Button>
          <div
            className="profile-hero-identity w-full"
            aria-hidden={person ? undefined : true}
          >
            <div className="profile-links" aria-hidden="true">
              <Skeleton className="size-9" />
              <Skeleton className="size-9" />
            </div>
            {person ? (
              <h1 id="person-heading" className="min-w-0 break-words">
                {person.name}
              </h1>
            ) : (
              <Skeleton className="h-8 w-40 max-w-full" />
            )}
          </div>
        </div>
        <div className="profile-details" aria-hidden="true">
          <div className="profile-biography space-y-2 max-w-prose">
            <Skeleton className="my-1 h-3 w-8" />
            <div className="space-y-3 py-1">
              {[0, 1, 2, 3].map((row) => (
                <Skeleton className="h-3 w-full" key={row} />
              ))}
            </div>
            <Skeleton className="h-5 w-20" />
          </div>
          <div className="profile-genres">
            <Skeleton className="my-1 h-3 w-16" />
            <GenreTagsSkeleton />
          </div>
        </div>
        <div className="profile-facts" aria-hidden="true">
          <Skeleton className="my-1 h-3 w-16" />
          <dl className="profile-metadata profile-person-metadata">
            {["Liked:", "Skipped:", "Disliked:", "Cooldown until:"].map(
              (label) => (
                <div key={label}>
                  <dt>
                    <Skeleton className="my-1 h-3 w-full">
                      <span className="invisible">{label}</span>
                    </Skeleton>
                  </dt>
                  <dd>
                    <Skeleton className="my-1 h-3 w-8" />
                  </dd>
                </div>
              ),
            )}
          </dl>
        </div>
        <div className="profile-controls" aria-hidden="true">
          <Skeleton className="my-1 h-3 w-28" />
          <ArtistAffinitiesSkeleton />
        </div>
      </header>
      <ProfileSectionsSkeleton
        compact={false}
        alignCards={alignCards}
        label="Loading artist profile"
      />
    </>
  );
}
function BiographySkeleton({ compact }: { compact: boolean }) {
  return (
    <div
      className={
        compact
          ? "profile-biography space-y-2"
          : "profile-biography space-y-2 max-w-prose"
      }
      aria-hidden="true"
    >
      {compact ? (
        <>
          <Skeleton className="h-4 w-20" />
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-3/4" />
        </>
      ) : (
        <>
          <Skeleton className="my-1 h-3 w-8" />
          <div className="space-y-3 py-1">
            {[0, 1, 2, 3].map((row) => (
              <Skeleton className="h-3 w-full" key={row} />
            ))}
          </div>
          <Skeleton className="h-5 w-20" />
        </>
      )}
    </div>
  );
}

function peopleDirectoryQuery(
  filters: ArtistFilterChip[],
  search = JSON.stringify(filters),
) {
  return {
    queryKey: ["people", "dj", search] as const,
    initialPageParam: 0,
    queryFn: ({ pageParam }: { pageParam: number }) =>
      api<Page<Person>>(
        `/api/people?${artistFilterParams(filters, pageParam)}`,
      ),
    getNextPageParam: (
      last: Page<Person>,
      _pages: Page<Person>[],
      offset: number,
    ) =>
      last.items.length && offset + last.items.length < last.total
        ? offset + last.items.length
        : undefined,
  };
}

export function prefetchPeopleDirectory() {
  return queryClient.prefetchInfiniteQuery(peopleDirectoryQuery([], "[]"));
}
function getProfileRecommendations(id: number, role?: Role, offset = 0) {
  return api<Page<Track>>(
    `/api/people/${id}/recommendations?${new URLSearchParams({ ...(role ? { role } : {}), limit: String(profilePageSize), offset: String(offset) })}`,
  );
}
function ProfileTracksSkeleton({
  compact,
  count = 2,
  label = "Loading tracks",
}: {
  compact: boolean;
  count?: number;
  label?: string;
}) {
  return (
    <div className="profile-rows" role="status" aria-label={label}>
      <span className="sr-only">{label}…</span>
      {Array.from({ length: count }, (_, row) =>
        compact ? (
          <MobileListRowSkeleton key={row} variant="cover" />
        ) : (
          <MediaCard
            key={row}
            loading
            layout="recommendation"
            {...profileTrackFacts("recommendations")}
          />
        ),
      )}
    </div>
  );
}
function PhoneTrackFacts({
  section,
  item,
}: {
  section: "recommendations" | "collection";
  item: Track;
}) {
  const { facts, metadata } = profileTrackFacts(section, item);
  return (
    <div className="phone-track-dates profile-track-facts">
      {metadata.length > 0 && (
        <div className="profile-song-metadata">
          {metadata.map(({ label, value }) =>
            label === "Genre" ? (
              <div key={label}>{value}</div>
            ) : (
              <span key={label}>
                {label} {value}
              </span>
            ),
          )}
        </div>
      )}
      {facts.map(({ label, value }) => (
        <span key={label}>
          {label} {value}
        </span>
      ))}
    </div>
  );
}

function profileSectionPage(
  id: number,
  role: Role,
  section: ProfileSection,
  offset: number,
  asyncRecommendations: boolean,
): Promise<Page<Track | Appearance>> {
  if (asyncRecommendations) return getProfileRecommendations(id, role, offset);
  return getProfile(id, role, offset).then(
    (profile) =>
      profile[section] ?? getProfileRecommendations(id, role, offset),
  );
}
function profileSectionsReady(
  profile: PersonProfile,
  expanded: string[],
  id: number,
) {
  return expanded.every((section) => {
    const key = section as ProfileSection;
    const saved = readLibraryLocation(`artist-${id}-${key}`).count ?? 0;
    if (!saved) return true;
    const data = queryClient.getQueryData<
      InfiniteData<Page<Track | Appearance>>
    >(["people", id, profile.role, key]);
    const total = profile[key]?.total ?? data?.pages[0]?.total;
    if (total === undefined) return false;
    const loaded =
      data?.pages.reduce((count, page) => count + page.items.length, 0) ?? 0;
    return loaded >= Math.min(saved, total);
  });
}
function renderProfileRows({
  section,
  pages,
  tracks,
  compact,
  inspect,
  play,
  library,
}: {
  section: ProfileSection;
  pages: Page<Track | Appearance>[];
  tracks: Track[];
  compact: boolean;
  inspect: ReturnType<typeof useOpenTrack>;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
}): ReactNode[] {
  if (section === "tracklists") {
    return pages
      .flatMap((page) => page.items as Appearance[])
      .map((item, index) => (
        <Card key={`${item.url}-${index}`} className="profile-item-card">
          <SetLink item={item} />
        </Card>
      ));
  }
  return tracks.map((item) =>
    compact && inspect ? (
      <PhoneTrackRow
        key={item.track_id}
        track={item}
        play={() => play(item, tracks)}
        inspect={() => inspect(item, tracks)}
      >
        <PhoneTrackFacts section={section} item={item} />
      </PhoneTrackRow>
    ) : (
      <MediaCard
        key={item.track_id}
        layout={section === "recommendations" ? "recommendation" : "collection"}
        {...profileTrackFacts(section, item)}
        identity={
          <TrackPlaybackButton
            track={item}
            position={0}
            artwork
            showTooltip={false}
            onPlay={() => play(item, tracks)}
          >
            <TrackTitle track={item} />
          </TrackPlaybackButton>
        }
        actions={() =>
          section === "recommendations" && (
            <ReviewActions track={item} library={library} />
          )
        }
        footer={
          section === "recommendations" &&
          item.verdict && (
            <span className="sr-only">{labels[item.verdict]}</span>
          )
        }
      />
    ),
  );
}

function useProfileRowLocation({
  id,
  section,
  scroll,
  ready,
  loadedCount,
  hasNextPage,
  isFetching,
  isError,
  fetchNextPage,
}: {
  id: number;
  section: ProfileSection;
  scroll: React.RefObject<HTMLDivElement | null>;
  ready: boolean;
  loadedCount: number;
  hasNextPage: boolean;
  isFetching: boolean;
  isError: boolean;
  fetchNextPage: () => Promise<unknown>;
}) {
  const savedCount = useRef(
    readLibraryLocation(`artist-${id}-${section}`).count ?? 0,
  );
  useEffect(() => {
    if (!ready) return;
    if (
      loadedCount < savedCount.current &&
      hasNextPage &&
      !isFetching &&
      !isError
    )
      void fetchNextPage();
    if (loadedCount >= savedCount.current || !hasNextPage)
      saveLibraryLocation(`artist-${id}-${section}`, { count: loadedCount });
  }, [
    id,
    section,
    ready,
    loadedCount,
    hasNextPage,
    isFetching,
    isError,
    fetchNextPage,
  ]);
  const restoredScroll = useRef(false);
  useLayoutEffect(() => {
    if (
      !ready ||
      restoredScroll.current ||
      isFetching ||
      (hasNextPage && loadedCount < savedCount.current)
    )
      return;
    const frame = requestAnimationFrame(() => {
      if (scroll.current)
        scroll.current.scrollTop =
          readLibraryLocation(`artist-${id}-${section}`).scrollTop ?? 0;
      restoredScroll.current = true;
    });
    return () => cancelAnimationFrame(frame);
  }, [id, section, scroll, ready, loadedCount, isFetching, hasNextPage]);
  useEffect(() => {
    const region = scroll.current;
    const save = () => {
      if (restoredScroll.current)
        saveLibraryLocation(`artist-${id}-${section}`, {
          scrollTop: region?.scrollTop ?? 0,
          count: loadedCount,
        });
    };
    region?.addEventListener("scroll", save, { passive: true });
    window.addEventListener("pagehide", save);
    return () => {
      save();
      region?.removeEventListener("scroll", save);
      window.removeEventListener("pagehide", save);
    };
  }, [id, section, scroll, loadedCount]);
}

function ProfileRows({
  id,
  role,
  section,
  initial,
  play,
  library,
}: {
  id: number;
  role: Role;
  section: ProfileSection;
  initial: PersonProfile;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
}) {
  const initialSection = initial[section];
  const asyncRecommendations = section === "recommendations" && !initialSection;
  const query = useInfiniteQuery<Page<Track | Appearance>>({
    queryKey: ["people", id, role, section],
    initialPageParam: 0,
    initialData: initialSection
      ? { pages: [initialSection], pageParams: [0] }
      : undefined,
    queryFn: ({ pageParam }) =>
      profileSectionPage(
        id,
        role,
        section,
        pageParam as number,
        asyncRecommendations,
      ),
    getNextPageParam: (last, _pages, offset) =>
      (offset as number) + profilePageSize < last.total
        ? (offset as number) + profilePageSize
        : undefined,
  });
  const compact = useMobile();
  const inspect = useOpenTrack();
  const locationKey = `artist-${id}-${section}`;
  const [showAll, setShowAll] = useState(
    () => readLibraryLocation(locationKey).showAll ?? false,
  );
  const total = query.data?.pages[0]?.total ?? 0;
  const preview = compact && !showAll && total > 3;
  const scroll = useRef<HTMLDivElement>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const tracks = useMemo(
    () =>
      section === "tracklists" || !query.data
        ? []
        : query.data.pages.flatMap((page) => page.items as Track[]),
    [query.data, section],
  );
  useEffect(() => {
    if (tracks.length) void requestArtwork(tracks);
  }, [tracks]);
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  useInfiniteScroll(sentinel, {
    enabled: !preview && !!query.data,
    hasNextPage,
    isFetching,
    isError,
    onLoad: fetchNextPage,
    rootRef: scroll,
    disconnectOnIntersect: false,
  });
  const loadedCount =
    query.data?.pages.reduce((count, page) => count + page.items.length, 0) ??
    0;
  useProfileRowLocation({
    id,
    section,
    scroll,
    ready: !!query.data,
    loadedCount,
    hasNextPage,
    isFetching,
    isError,
    fetchNextPage,
  });
  const rows = query.data
    ? renderProfileRows({
        section,
        pages: query.data.pages,
        tracks,
        compact,
        inspect,
        play,
        library,
      })
    : [];
  return (
    <LoadingTransition
      loading={query.isPending}
      className="profile-fill-transition"
      fallback={<ProfileTracksSkeleton compact={compact} />}
    >
      {query.error && !query.data ? (
        <RetryState retry={() => void query.refetch()} />
      ) : (
        <div
          ref={scroll}
          className="profile-rows"
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to tooltip text or a scrollable region.
          tabIndex={total ? 0 : undefined}
          role="region"
          aria-label={profileSectionLabel(section, compact)}
        >
          {!total && (
            <EmptyState compact>
              <p>{profileSectionEmpty[section]}</p>
            </EmptyState>
          )}
          {preview ? rows.slice(0, 3) : rows}
          <ProfileRowsFooter
            compact={compact}
            preview={preview}
            total={total}
            hasNextPage={hasNextPage}
            isFetching={isFetching}
            error={query.error}
            sentinel={sentinel}
            onShowAll={() => {
              setShowAll(true);
              saveLibraryLocation(locationKey, { showAll: true });
            }}
            onRetry={() =>
              void (query.isFetchNextPageError
                ? query.fetchNextPage()
                : query.refetch())
            }
          />
        </div>
      )}
    </LoadingTransition>
  );
}
const profileSectionEmpty: Record<ProfileSection, string> = {
  recommendations: "No recommendations or reviewed tracks.",
  collection: "No tracks in your collection.",
  tracklists: "No sets yet.",
};
function profileSectionLabel(section: ProfileSection, compact: boolean) {
  if (compact && section === "recommendations") return "Tracks";
  return profileSections.find(([key]) => key === section)?.[1];
}
function ProfileRowsFooter({
  compact,
  preview,
  total,
  hasNextPage,
  isFetching,
  error,
  sentinel,
  onShowAll,
  onRetry,
}: {
  compact: boolean;
  preview: boolean;
  total: number;
  hasNextPage: boolean;
  isFetching: boolean;
  error: Error | null;
  sentinel: React.RefObject<HTMLDivElement | null>;
  onShowAll: () => void;
  onRetry: () => void;
}) {
  return (
    <>
      {preview && (
        <Button
          variant="ghost"
          className="min-h-11 text-primary"
          onClick={onShowAll}
        >
          Show all {total}
        </Button>
      )}
      {error && <Failure error={error} retry={onRetry} />}
      {!preview && hasNextPage && (
        <div ref={sentinel} className="min-h-px">
          {isFetching && !error && (
            <ProfileTracksSkeleton
              compact={compact}
              count={2}
              label="Loading more items"
            />
          )}
        </div>
      )}
    </>
  );
}
function ProfileSectionItem({
  id,
  person,
  section,
  title,
  count,
  compact,
  play,
  library,
}: {
  id: number;
  person: PersonProfile;
  section: ProfileSection;
  title: string;
  count?: number;
  compact: boolean;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
}) {
  const rows = (
    <ProfileRows
      id={id}
      role={person.role}
      section={section}
      initial={person}
      play={play}
      library={library}
    />
  );
  if (compact) {
    return (
      <InspectorSection
        panel
        value={section}
        title={section === "recommendations" ? "Tracks" : title}
        count={count}
        className={`profile-section profile-section-${section}`}
      >
        {rows}
      </InspectorSection>
    );
  }
  return (
    <AccordionItem
      value={section}
      className={`profile-section profile-section-${section}`}
    >
      <AccordionTrigger className="px-1 text-base font-semibold">
        <span className="flex items-baseline gap-3">
          {title}
          {count !== undefined && (
            <span className="text-sm font-normal text-muted-foreground">
              {count}
            </span>
          )}
        </span>
      </AccordionTrigger>
      <AccordionContent className="pb-0">{rows}</AccordionContent>
    </AccordionItem>
  );
}

function useProfileRecommendations(id: number, person?: PersonProfile) {
  return useInfiniteQuery<Page<Track>>({
    queryKey: ["people", id, person?.role, "recommendations"],
    initialPageParam: 0,
    enabled: !!person && !person.recommendations,
    queryFn: ({ pageParam }) =>
      profileSectionPage(
        id,
        person?.role as Role,
        "recommendations",
        pageParam as number,
        !person?.recommendations,
      ) as Promise<Page<Track>>,
    getNextPageParam: (last, _pages, offset) =>
      (offset as number) + profilePageSize < last.total
        ? (offset as number) + profilePageSize
        : undefined,
  });
}

function Profile({
  id,
  summary,
  onBack,
  play,
  library,
  digSelection,
}: {
  id: number;
  summary?: Person;
  onBack: () => void;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
  digSelection: ReturnType<typeof useDigSelection>;
}) {
  const alignCards = useAlignedMediaCards();
  const compact = useMobile();
  const query = useQuery({
    queryKey: ["people", id],
    queryFn: () => getProfile(id),
  });
  const recommendationsQuery = useProfileRecommendations(id, query.data);
  const [expanded, setExpanded] = useState(
    () =>
      readLibraryLocation(`artist-${id}`).sections ?? [
        "recommendations",
        "collection",
        "tracklists",
      ],
  );
  useIsFetching({ queryKey: ["people", id] });
  const savedProfile = useRef(readLibraryLocation(`artist-${id}`));
  const restored = useRef(false);
  useEffect(() => {
    if (!query.data || restored.current) return;
    if (!profileSectionsReady(query.data, expanded, id)) return;
    let nextFrame: number;
    const frame = requestAnimationFrame(() => {
      nextFrame = requestAnimationFrame(() => {
        if (
          restored.current ||
          queryClient.isFetching({ queryKey: ["people", id] })
        )
          return;
        const main = document.querySelector("main");
        if (main) main.scrollTop = savedProfile.current.scrollTop ?? 0;
        restored.current = true;
      });
    });
    return () => {
      cancelAnimationFrame(frame);
      cancelAnimationFrame(nextFrame);
    };
  });
  useEffect(() => {
    const main = document.querySelector("main");
    const save = () => {
      if (restored.current)
        saveLibraryLocation(`artist-${id}`, {
          scrollTop: main?.scrollTop ?? 0,
        });
    };
    main?.addEventListener("scroll", save, { passive: true });
    window.addEventListener("pagehide", save);
    return () => {
      main?.removeEventListener("scroll", save);
      window.removeEventListener("pagehide", save);
    };
  }, [id]);
  const person = query.data;
  const headerPerson = person ?? summary;
  const pendingDetails = query.isPending && !person;
  useEffect(() => {
    if (person?.biography_pending)
      void requestArtwork(
        [],
        [
          {
            name: person.name,
            person_id: person.person_id,
            artwork: person.artwork,
            biography_pending: true,
          },
        ],
      );
  }, [person]);
  const biography = headerPerson?.artwork?.find((image) => image.biography);
  const profileLinks =
    headerPerson?.artwork?.filter((image) => safeUrl(image.profile_url)) ?? [];
  const profiles = profileLinks.length ? (
    <div className="profile-links" aria-label="Profiles">
      {profileLinks.map((image) => {
        const label = image.provider_label || image.provider;
        return (
          <Button
            key={image.provider}
            variant="ghost"
            size="icon"
            tooltip={`${label} profile`}
            asChild
          >
            <ExternalLink
              href={image.profile_url}
              aria-label={`Open ${headerPerson?.name} in ${label}`}
            >
              <ProviderIcon provider={image.provider ?? ""} />
            </ExternalLink>
          </Button>
        );
      })}
    </div>
  ) : null;
  const [bioOpen, setBioOpen] = useScreenDialog("biography");
  const renderProfileFacts = () =>
    headerPerson && (
      <div className="profile-facts" data-mobile-panel="content">
        <h2 className="text-sm font-semibold">Reviews</h2>
        <dl className="profile-metadata profile-person-metadata">
          {(
            [
              ["Liked", headerPerson.liked_tracks],
              [compact ? "Passed" : "Skipped", headerPerson.skipped_tracks],
              ["Disliked", headerPerson.disliked_tracks],
            ] as const
          ).map(([label, value]) => (
            <div key={label}>
              <dt>
                {label}
                <span className={compact ? "sr-only" : undefined}>:</span>
              </dt>
              <dd>
                <LoadingTransition
                  inline
                  loading={value == null && pendingDetails}
                  fallback={
                    <Skeleton className="my-1 h-3 w-8" aria-hidden="true" />
                  }
                >
                  {value ?? 0}
                </LoadingTransition>
              </dd>
            </div>
          ))}
          {headerPerson.search_waits?.map((wait) => (
            <div key={wait.source}>
              <dt>
                Cooldown until
                {(headerPerson.search_waits?.length ?? 0) > 1 &&
                  ` (${wait.source})`}
                :
              </dt>
              <dd>
                <Hint
                  content={`${wait.source}: ${new Date(wait.until).toLocaleDateString("en-GB")}`}
                >
                  <time dateTime={wait.until}>
                    {new Date(wait.until).toLocaleDateString("en-GB", {
                      day: "numeric",
                      month: "short",
                    })}
                  </time>
                </Hint>
              </dd>
            </div>
          ))}
        </dl>
      </div>
    );
  const renderProfileDetails = () =>
    headerPerson &&
    (biography?.biography ||
      pendingDetails ||
      (compact ? profiles : !!headerPerson.genre_tags?.length)) && (
      <div className="profile-details" data-mobile-panel="content">
        <LoadingTransition
          loading={!biography?.biography && pendingDetails}
          fallback={<BiographySkeleton compact={compact} />}
        >
          {biography?.biography ? (
            <div className="profile-biography space-y-2 max-w-prose">
              <h2 className="text-sm font-semibold">Bio</h2>
              <p className="line-clamp-3 min-[851px]:line-clamp-4 text-sm text-muted-foreground leading-relaxed">
                {biography.biography}
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <Dialog open={bioOpen} onOpenChange={setBioOpen}>
                  <DialogTrigger asChild>
                    <Button variant="link" size="sm" className="h-auto p-0">
                      Read more
                    </Button>
                  </DialogTrigger>
                  <ScreenDialogContent title={`Bio of ${headerPerson.name}`}>
                    <div
                      className={
                        compact
                          ? "min-h-0 overflow-y-auto space-y-4"
                          : "max-h-[60dvh] overflow-y-auto space-y-4 text-sm leading-relaxed"
                      }
                    >
                      {biography.biography
                        .split("\n\n")
                        .map((paragraph, index) => (
                          <p key={index}>{paragraph}</p>
                        ))}
                    </div>
                  </ScreenDialogContent>
                </Dialog>
                {compact && profiles}
              </div>
            </div>
          ) : null}
        </LoadingTransition>
        {compact && !biography?.biography && profiles}
        {!compact && !!headerPerson.genre_tags?.length && (
          <section className="profile-genres" aria-label="Genres">
            <h2 className="text-sm font-semibold">Genres</h2>
            <ul className="profile-genre-tags">
              <GenreTagItems genres={headerPerson.genre_tags} />
            </ul>
          </section>
        )}
      </div>
    );
  const renderTrust = () =>
    headerPerson && (
      <div className="profile-controls" data-mobile-panel="content">
        <h2 className="text-sm font-semibold">Trust Settings</h2>
        <ArtistAffinities personId={id} initial={headerPerson.affinities} />
      </div>
    );
  function renderProfileHeader() {
    if (!headerPerson) return null;
    const cardPerson: Person =
      "collection" in headerPerson
        ? { ...headerPerson, tracklists: headerPerson.tracklists.total }
        : headerPerson;
    const collectionTotal = person
      ? person.collection.total
      : headerPerson.collection_tracks;
    return compact ? (
      <MobilePanel variant="stack" className="mobile-profile-heading">
        <MediaCard
          layout="portrait"
          person={cardPerson}
          identity={<h1 id="person-heading">{headerPerson.name}</h1>}
          summary={
            collectionTotal != null ? (
              <CollectionCount total={collectionTotal} />
            ) : (
              <Skeleton className="h-4 w-16" aria-hidden="true" />
            )
          }
          actions={(tile) => (
            <DigToggle
              iconOnly
              person={cardPerson}
              selection={digSelection}
              className={tile}
            />
          )}
        />
        {renderProfileDetails()}
        {renderProfileFacts()}
        {renderTrust()}
      </MobilePanel>
    ) : (
      <header
        className={`profile-heading${biography?.biography || headerPerson.genre_tags?.length || pendingDetails ? "" : " profile-heading-no-bio"}`}
      >
        <DigToggle
          person={{
            name: headerPerson.name,
            person_id: headerPerson.person_id,
            artwork: headerPerson.artwork,
            profile_url: headerPerson.profile_url,
          }}
          selection={digSelection}
          className="profile-dig-toggle"
        />
        <div className="profile-portrait">
          <Portrait person={headerPerson} className="profile-hero-image" />
          <Button
            variant="ghost"
            size="icon"
            className="profile-back"
            aria-label="Back"
            tooltip="Back"
            onClick={onBack}
          >
            <ArrowLeft />
          </Button>
          <div className="profile-hero-identity">
            {profiles}
            <h1 id="person-heading" className="min-w-0 break-words">
              {headerPerson.name}
            </h1>
          </div>
        </div>
        {renderProfileDetails()}
        {renderProfileFacts()}
        {renderTrust()}
      </header>
    );
  }
  return (
    <div className="person-profile">
      {compact && (
        <WorkspaceHeader>
          <header className="artist-toolbar">
            <ScreenHeading
              leading={
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Back"
                  onClick={onBack}
                >
                  <ArrowLeft />
                </Button>
              }
            >
              Artists
            </ScreenHeading>
          </header>
        </WorkspaceHeader>
      )}
      {!compact && query.error && !person && (
        <Button variant="ghost" aria-label="Back" onClick={onBack}>
          <ArrowLeft />
          Back
        </Button>
      )}
      <LoadingTransition
        loading={query.isPending && !summary}
        className="profile-fill-transition"
        fallback={<ProfileSkeleton onBack={onBack} />}
      >
        {query.error && !person ? (
          <RetryState retry={() => void query.refetch()} />
        ) : (
          headerPerson && (
            <>
              {query.error && (
                <Failure
                  error={query.error}
                  retry={() => void query.refetch()}
                />
              )}
              {renderProfileHeader()}
              <DigSelectionError selection={digSelection} />
              <LoadingTransition
                loading={!person}
                className="profile-fill-transition"
                fallback={
                  <ProfileSectionsSkeleton
                    compact={compact}
                    alignCards={alignCards}
                  />
                }
              >
                {person && (
                  <Accordion
                    ref={alignCards}
                    className="profile-sections"
                    data-mobile-panel="stack"
                    type="multiple"
                    value={expanded}
                    onValueChange={(sections) => {
                      setExpanded(sections);
                      saveLibraryLocation(`artist-${id}`, { sections });
                    }}
                  >
                    {profileSections.map(([section, title]) => (
                      <ProfileSectionItem
                        key={section}
                        id={id}
                        person={person}
                        section={section}
                        title={title}
                        count={
                          person[section]?.total ??
                          (section === "recommendations"
                            ? recommendationsQuery.data?.pages[0]?.total
                            : undefined)
                        }
                        compact={compact}
                        play={play}
                        library={library}
                      />
                    ))}
                  </Accordion>
                )}
              </LoadingTransition>
            </>
          )
        )}
      </LoadingTransition>
    </div>
  );
}
export function People({
  filters,
  personId,
  onProfile,
  play,
  library,
}: {
  filters: ArtistFilterChip[];
  personId?: number;
  onProfile: (id?: number) => void;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
}) {
  const compact = useMobile();
  const digSelection = useDigSelection();
  const search = JSON.stringify(filters);
  const filtered = filters.length > 0;
  const more = useRef<HTMLDivElement>(null);
  const restoration = useRef({
    search,
    personId,
    saved: readLibraryLocation("artists"),
    done: false,
  });
  if (
    restoration.current.search !== search ||
    restoration.current.personId !== personId
  )
    restoration.current = {
      search,
      personId,
      saved: readLibraryLocation("artists"),
      done: false,
    };
  const query = useInfiniteQuery({
    ...peopleDirectoryQuery(filters, search),
    enabled: !personId,
  });
  const portraits = useQuery<Record<number, Person>>({
    queryKey: ["artwork-people"],
    enabled: false,
    initialData: {},
  });
  const people = useMemo(
    () =>
      query.data?.pages
        .flatMap((page) => page.items)
        .map((person) => {
          const portrait =
            person.person_id === undefined
              ? undefined
              : portraits.data[person.person_id];
          return portrait ? { ...person, artwork: portrait.artwork } : person;
        }) ?? [],
    [query.data, portraits.data],
  );
  useEffect(() => {
    if (!personId && people.length) void requestArtwork([], people);
  }, [personId, people]);
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  const enterDelay = useAppendStagger(people.length, search);
  useInfiniteScroll(more, {
    enabled: !personId,
    scope: search,
    hasNextPage,
    isFetching,
    isError,
    onLoad: fetchNextPage,
    waitForScroll: people.length <= 12,
  });
  useLayoutEffect(() => {
    const state = restoration.current;
    if (personId || query.isPending || state.done || isFetching || isError)
      return;
    const matching = (state.saved.search ?? "[]").trim() === search;
    if (matching && people.length < (state.saved.count ?? 0) && hasNextPage) {
      void fetchNextPage();
      return;
    }
    const frame = requestAnimationFrame(() => {
      const main = document.querySelector("main");
      if (main) main.scrollTop = matching ? (state.saved.scrollTop ?? 0) : 0;
      state.done = true;
    });
    return () => cancelAnimationFrame(frame);
  }, [
    personId,
    query.isPending,
    search,
    people.length,
    isFetching,
    isError,
    hasNextPage,
    fetchNextPage,
  ]);
  useEffect(() => {
    if (personId) return;
    const main = document.querySelector("main");
    const save = () => {
      if (restoration.current.done)
        saveLibraryLocation("artists", {
          search,
          scrollTop: main?.scrollTop ?? 0,
          count: people.length,
        });
    };
    main?.addEventListener("scroll", save, { passive: true });
    window.addEventListener("pagehide", save);
    return () => {
      save();
      main?.removeEventListener("scroll", save);
      window.removeEventListener("pagehide", save);
    };
  }, [personId, people.length, search]);
  if (personId)
    return (
      <Profile
        key={personId}
        id={personId}
        summary={people.find((person) => person.person_id === personId)}
        onBack={() => onProfile()}
        play={play}
        library={library}
        digSelection={digSelection}
      />
    );
  return (
    <div className="people-directory flex flex-col gap-6">
      <p id="people-priority-help" className="sr-only">
        Producer and Selector trust summaries use collection, listening and
        reviews. Changes adjust only the selected role.
      </p>
      <DigSelectionError selection={digSelection} />
      <LoadingTransition
        loading={query.isPending}
        fallback={<PeopleSkeleton />}
      >
        {query.error && !query.data ? (
          <RetryState retry={() => void query.refetch()} />
        ) : (
          <>
            {!people.length && (
              <EmptyState>
                <p>
                  {filtered
                    ? "No artists match your filters."
                    : "Sync your collection to see your artists."}
                </p>
              </EmptyState>
            )}
            <MobilePanel
              variant="stack"
              className="people-grid"
              aria-label="Artists"
            >
              {people.map((person, index) => {
                const delay = enterDelay(index);
                return (
                  <MediaCard
                    layout={compact ? "portrait" : "artist"}
                    className={compact ? "person-row" : undefined}
                    style={
                      delay
                        ? ({
                            "--item-enter-delay": `${delay}ms`,
                          } as CSSProperties)
                        : undefined
                    }
                    summary={
                      <CollectionCount total={person.collection_tracks ?? 0} />
                    }
                    selection={
                      compact && (
                        <button
                          type="button"
                          aria-label={person.name}
                          onPointerEnter={() =>
                            prefetchProfile(person.person_id)
                          }
                          onFocus={() => prefetchProfile(person.person_id)}
                          onClick={() => onProfile(person.person_id)}
                        />
                      )
                    }
                    role="article"
                    key={person.person_id || person.name}
                    person={person}
                    identity={
                      !compact ? (
                        <Button
                          variant="link"
                          className="person-name h-auto justify-start whitespace-normal p-0 text-left text-base font-semibold text-foreground"
                          onPointerEnter={() =>
                            prefetchProfile(person.person_id)
                          }
                          onFocus={() => prefetchProfile(person.person_id)}
                          onClick={() => onProfile(person.person_id)}
                        >
                          {person.name}
                        </Button>
                      ) : (
                        person.name
                      )
                    }
                    facts={artistFacts(person)}
                    actions={(className) => (
                      <DigToggle
                        iconOnly
                        className={className}
                        person={person}
                        selection={digSelection}
                      />
                    )}
                    supplementary={artistSupplementary(person)}
                  />
                );
              })}
            </MobilePanel>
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
              <>
                <div ref={more} className="h-px" aria-hidden="true" />
                {isFetching && !query.error && (
                  <div className={compact ? "mt-[var(--item-inset)]" : "mt-3"}>
                    <PeopleSkeleton
                      count={compact ? 1 : 3}
                      label="Loading more artists"
                    />
                  </div>
                )}
              </>
            )}
          </>
        )}
      </LoadingTransition>
    </div>
  );
}

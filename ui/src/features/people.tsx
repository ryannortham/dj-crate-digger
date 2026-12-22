import { ArtistGenreTags, GenreTagItems } from "@/components/artist-genre-tags";
import { LoadingTransition } from "@/components/loading-transition";
import { TrackListPanel } from "@/components/track-list-panel";
import { WorkspaceHeader } from "@/components/workspace-panel";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import { EmptyState, RetryState } from "@/components/empty-state";
import { useAlignedMediaCards } from "@/hooks/use-aligned-media-cards";
import {
  readLibraryLocation,
  saveLibraryLocation,
} from "@/lib/library-location";
import { ReviewIcon } from "@/components/feedback-actions";
import { GenreTag } from "@/components/genre-tag";
import { Hint } from "@/components/ui/tooltip";
import {
  ArtistAffinities,
  ArtistAffinitiesSkeleton,
} from "@/components/artist-affinities";
import { ProviderIcon } from "@/components/provider-icon";
import { requestArtwork } from "@/features/artwork-loader";
import { MediaCard, type CardFact } from "@/components/media-card";
import { Skeleton } from "@/components/ui/skeleton";
import "./compact-people.css";
import { useMobile } from "@/hooks/use-mobile";
import { ArrowLeft, ChevronDown } from "lucide-react";
import { Accordion } from "@/components/ui/accordion";
import { InspectorSection } from "@/components/inspector-section";
import { SetsPanel } from "@/components/sets-panel";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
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
import { ExternalLink, Failure, ListLoading } from "@/components/shared";
import { Portrait } from "@/components/artwork";
import { ReviewActions, type LibraryState } from "./library";
import { artistFilterParams, type ArtistFilterChip } from "./artist-filters";

type ProfileSection = "recommendations" | "collection" | "tracklists";
const profileSections = [
  ["recommendations", "Listen"],
  ["collection", "Collection"],
  ["tracklists", "Sets"],
] as const;
const shortDate = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
});

function cooldownDate(wait: NonNullable<Person["search_waits"]>[number]) {
  const date = new Date(wait.until);
  return (
    <Hint content={`${wait.source}: ${date.toLocaleDateString("en-GB")}`}>
      <time className="fact-value" dateTime={wait.until}>
        {shortDate.format(date)}
      </time>
    </Hint>
  );
}

function artistFacts(person: Person): CardFact[] {
  return [
    {
      label: "Collection",
      value: (person.collection_tracks ?? 0).toLocaleString("en-GB"),
    },
    { label: "Sets", value: (person.tracklists ?? 0).toLocaleString("en-GB") },
    {
      label: "Liked",
      value: (person.liked_tracks ?? 0).toLocaleString("en-GB"),
    },
    ...(person.search_waits ?? []).map((wait) => ({
      label: "Cooldown until",
      className: "person-search",
      value: cooldownDate(wait),
    })),
  ];
}
function artistSupplementary(person: Person) {
  return (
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
  );
}
function profileTrackFacts(
  section: "recommendations" | "collection",
  item: Track,
) {
  function activityDate(value?: string | null) {
    return value && <time dateTime={value}>{dateLabel(value)}</time>;
  }
  const facts: CardFact[] =
    section === "recommendations"
      ? [
          {
            label: "Recommended",
            value: activityDate(item.recommended_at),
          },
          {
            label: "Reviewed",
            className: "profile-reviewed-date",
            value: activityDate(item.reviewed_at),
          },
        ]
      : [
          { label: "Plays", value: item.play_count?.toLocaleString("en-GB") },
          {
            label: "Last played",
            value: activityDate(item.last_played),
          },
          {
            label: "Added",
            value: activityDate(item.date_added),
          },
        ];
  const genre: CardFact = {
    label: "Genre",
    value: item.genre && (
      <ul className="profile-genre-tags" aria-label="Genre">
        <GenreTag asChild>
          <li>{item.genre}</li>
        </GenreTag>
      </ul>
    ),
  };
  const mix: CardFact[] = [
    { label: "BPM", value: item.bpm || null },
    { label: "Key", value: item.musical_key },
  ];
  const visible = (row: CardFact) => row.value != null && row.value !== "";
  return {
    facts: facts.filter(visible),
    genre: visible(genre) ? genre : null,
    mix: mix.filter(visible),
  };
}
function CollectionCount({ total }: { total: number }) {
  return (
    <span>
      {total} {total === 1 ? "track" : "tracks"}
      <span className="sr-only"> in collection</span>
    </span>
  );
}

function ProfileSectionsLoading({
  compact,
  label = "Loading artist sections",
}: {
  compact: boolean;
  label?: string;
}) {
  return (
    <Accordion
      type="multiple"
      disabled
      defaultValue={profileSections.map(([section]) => section)}
      data-mobile-panel="stack"
      role="status"
      aria-label={label}
      className="profile-sections"
    >
      <span className="sr-only">{label}…</span>
      {profileSections.map(([section, name]) => {
        const title = profileSectionLabel(section, name, compact);
        const className = `profile-section profile-section-${section}`;
        return section === "tracklists" ? (
          <SetsPanel
            key={section}
            className={className}
            value={section}
            loading
          />
        ) : (
          <InspectorSection
            key={section}
            className={className}
            value={section}
            title={title}
          >
            <ListLoading label={`Loading ${title}`} />
          </InspectorSection>
        );
      })}
    </Accordion>
  );
}
function ProfileSkeleton() {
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
          loading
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
        <div aria-hidden="true">
          <ProfileSectionsLoading compact />
        </div>
      </MobilePanel>
    );
  return (
    <>
      <header className="profile-heading profile-loading">
        <div className="profile-portrait">
          <Skeleton className="profile-hero-image" />
          <div className="profile-hero-identity w-full" aria-hidden="true">
            <Skeleton className="h-8 w-40 max-w-full" />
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
        </div>
        <div className="profile-facts" aria-hidden="true">
          <Skeleton className="my-1 h-3 w-16" />
          <dl className="profile-metadata profile-person-metadata">
            {["Liked:", "Passed:", "Disliked:", "Cooldown until:"].map(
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
      <ProfileSectionsLoading compact={false} label="Loading artist profile" />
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
function phoneTrackFacts(
  section: "recommendations" | "collection",
  item: Track,
) {
  const { facts, genre, mix } = profileTrackFacts(section, item);
  const hasMetadata = !!genre || mix.length > 0;
  if (!facts.length && !hasMetadata) return null;
  return (
    <div className="profile-track-facts">
      {hasMetadata && (
        <div className="profile-song-metadata">
          {genre?.value}
          {mix.length > 0 && (
            <dl className="profile-mix">
              {mix.map(({ label, value }) => (
                <div key={label}>
                  <dt>{label}:</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      )}
      {facts.length > 0 && (
        <dl className="profile-track-activity">
          {facts.map(({ label, value }) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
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

function useProfilePages(
  id: number,
  initial: PersonProfile,
  section: ProfileSection,
  open = true,
) {
  const role = initial.role;
  const initialSection = initial[section];
  const asyncRecommendations = section === "recommendations" && !initialSection;
  return useInfiniteQuery<Page<Track | Appearance>>({
    queryKey: ["people", id, role, section],
    // The separate recommendations request also supplies the collapsed count.
    enabled: open || asyncRecommendations,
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
}

function ProfileSets({ id, person }: { id: number; person: PersonProfile }) {
  const query = useProfilePages(id, person, "tracklists");
  const scroll = useRef<HTMLDivElement>(null);
  const pages = query.data?.pages ?? [person.tracklists];
  return (
    <SetsPanel
      value="tracklists"
      className="profile-section profile-section-tracklists"
      items={pages.flatMap((page) => page.items as Appearance[])}
      total={pages[0].total}
      locationKey={`artist-${id}-tracklists`}
      scrollRef={scroll}
      footer={(preview) => (
        <ProfileRowsFooter
          id={id}
          section="tracklists"
          query={query}
          scroll={scroll}
          preview={preview}
        />
      )}
    />
  );
}

function ProfileTracks({
  id,
  section,
  person,
  title,
  open,
  play,
  library,
}: {
  id: number;
  section: Exclude<ProfileSection, "tracklists">;
  person: PersonProfile;
  title: string;
  open: boolean;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
}) {
  const query = useProfilePages(id, person, section, open);
  const scroll = useRef<HTMLDivElement>(null);
  const tracks = useMemo(
    () => query.data?.pages.flatMap((page) => page.items as Track[]) ?? [],
    [query.data],
  );
  useEffect(() => {
    if (open && tracks.length) void requestArtwork(tracks);
  }, [open, tracks]);
  const recommendations = section === "recommendations";
  return (
    <TrackListPanel
      variant={recommendations ? "recommendation" : "collection"}
      title={title}
      value={section}
      className={`profile-section profile-section-${section}`}
      tracks={tracks}
      total={query.data?.pages[0]?.total}
      play={play}
      card={(track) => {
        const { facts, genre, mix } = profileTrackFacts(section, track);
        return {
          facts,
          metadata: genre ? [genre, ...mix] : mix,
          actions: () =>
            recommendations && (
              <ReviewActions track={track} library={library} />
            ),
          footer: recommendations && track.verdict && (
            <span className="sr-only">{labels[track.verdict]}</span>
          ),
        };
      }}
      phoneFacts={(item) => phoneTrackFacts(section, item)}
      emptyMessage={
        recommendations
          ? "No recommendations or reviewed tracks."
          : "No tracks in your collection."
      }
      locationKey={`artist-${id}-${section}`}
      scrollRef={scroll}
      loading={query.isPending}
      retry={
        query.error && !query.data ? () => void query.refetch() : undefined
      }
      footer={(preview) => (
        <ProfileRowsFooter
          id={id}
          section={section}
          query={query}
          scroll={scroll}
          preview={preview}
        />
      )}
    />
  );
}

function profileSectionLabel(
  section: ProfileSection,
  title: string,
  compact: boolean,
) {
  return compact && section === "recommendations" ? "Tracks" : title;
}

function ProfileRowsFooter({
  id,
  section,
  query,
  scroll,
  preview,
}: {
  id: number;
  section: ProfileSection;
  query: ReturnType<typeof useProfilePages>;
  scroll: React.RefObject<HTMLDivElement | null>;
  preview: boolean;
}) {
  const sentinel = useRef<HTMLDivElement>(null);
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
  return (
    <>
      {query.error && (
        <Failure
          error={query.error}
          retry={() =>
            void (query.isFetchNextPageError
              ? query.fetchNextPage()
              : query.refetch())
          }
        />
      )}
      {!preview && hasNextPage && (
        <div ref={sentinel} className="min-h-px">
          {query.isFetchingNextPage && !query.error && (
            <ListLoading label="Loading more items" />
          )}
        </div>
      )}
    </>
  );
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
  const [detailsOpen, setDetailsOpen] = useState(false);
  const query = useQuery({
    queryKey: ["people", id],
    queryFn: () => getProfile(id),
  });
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
              ["up", headerPerson.liked_tracks],
              ["dismiss", headerPerson.skipped_tracks],
              ["down", headerPerson.disliked_tracks],
            ] as const
          ).map(([verdict, value]) => (
            <div key={verdict} className="profile-review-total">
              <dt>
                {labels[verdict]}
                <span className={compact ? "sr-only" : undefined}>:</span>
              </dt>
              <dd>
                {compact && (
                  <ReviewIcon
                    verdict={verdict}
                    className="size-4 text-primary"
                  />
                )}
                <LoadingTransition
                  inline
                  loading={value == null && pendingDetails}
                  fallback={
                    <Skeleton className="my-1 h-3 w-8" aria-hidden="true" />
                  }
                >
                  {(value ?? 0).toLocaleString("en-GB")}
                </LoadingTransition>
              </dd>
            </div>
          ))}
          {!compact &&
            headerPerson.search_waits?.map((wait) => (
              <div key={wait.source}>
                <dt>
                  Cooldown until
                  {(headerPerson.search_waits?.length ?? 0) > 1 &&
                    ` (${wait.source})`}
                  :
                </dt>
                <dd>{cooldownDate(wait)}</dd>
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
              <div className="flex flex-wrap items-center justify-between gap-3">
                {compact && profiles}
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
          identity={
            <h1 id="person-heading" title={headerPerson.name}>
              {headerPerson.name}
            </h1>
          }
          summary={
            <>
              {collectionTotal != null ? (
                <CollectionCount total={collectionTotal} />
              ) : (
                <Skeleton className="h-4 w-16" aria-hidden="true" />
              )}
              {headerPerson.search_waits?.map((wait, _, waits) => (
                <span key={wait.source} className="profile-cooldown">
                  {waits.length > 1 && `${wait.source} · `}
                  Cooldown until: {cooldownDate(wait)}
                </span>
              ))}
            </>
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
        data-expanded={detailsOpen}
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
            <h1
              id="person-heading"
              className="truncate"
              title={headerPerson.name}
            >
              {headerPerson.name}
            </h1>
          </div>
        </div>
        <Button
          size="sm"
          className="profile-more"
          aria-expanded={detailsOpen}
          onClick={() => setDetailsOpen(!detailsOpen)}
        >
          Artist details
          <ChevronDown className={detailsOpen ? "rotate-180" : undefined} />
        </Button>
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
      {!compact && !headerPerson && (
        <Button variant="ghost" aria-label="Back" onClick={onBack}>
          <ArrowLeft />
          Back
        </Button>
      )}
      <LoadingTransition
        page={compact}
        loading={query.isPending && !summary}
        className="profile-fill-transition"
        fallback={<ProfileSkeleton />}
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
                fallback={<ProfileSectionsLoading compact={compact} />}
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
                    {profileSections.map(([section, title]) =>
                      section === "tracklists" ? (
                        <ProfileSets key={section} id={id} person={person} />
                      ) : (
                        <ProfileTracks
                          key={section}
                          id={id}
                          person={person}
                          section={section}
                          open={expanded.includes(section)}
                          title={profileSectionLabel(section, title, compact)}
                          play={play}
                          library={library}
                        />
                      ),
                    )}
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
    if (personId || query.isPending || state.done) return;
    const matching = (state.saved.search ?? "[]").trim() === search;
    if (
      matching &&
      people.length < (state.saved.count ?? 0) &&
      hasNextPage &&
      !isError
    ) {
      if (!isFetching) void fetchNextPage();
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
      // Sidebar navigation may already have reset the shared main viewport.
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
      <DigSelectionError selection={digSelection} />
      <LoadingTransition
        page={compact}
        loading={query.isPending}
        cardCount={people.length}
        cardScope={search}
        fallback={<ListLoading label="Loading artists" visible={!compact} />}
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
              {people.map((person) => (
                <MediaCard
                  layout={compact ? "portrait" : "artist"}
                  className={compact ? "person-row" : undefined}
                  summary={
                    <CollectionCount total={person.collection_tracks ?? 0} />
                  }
                  selection={
                    compact && (
                      <button
                        type="button"
                        aria-label={person.name}
                        onPointerEnter={() => prefetchProfile(person.person_id)}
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
                        onPointerEnter={() => prefetchProfile(person.person_id)}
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
              ))}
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
                {query.isFetchingNextPage && !query.error && (
                  <ListLoading label="Loading more artists" />
                )}
              </>
            )}
          </>
        )}
      </LoadingTransition>
    </div>
  );
}

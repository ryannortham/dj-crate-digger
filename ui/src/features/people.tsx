import {
  readLibraryLocation,
  saveLibraryLocation,
} from "@/lib/library-location";
import { Badge } from "@/components/ui/badge";
import {
  ArtistAffinities,
  ArtistAffinitiesSkeleton,
} from "@/components/artist-affinities";
import { ProviderIcon } from "@/components/provider-icon";
import { requestArtwork } from "@/features/artwork-loader";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import "./people-loading.css";
import { TrackTitle } from "@/components/track-title";
import { ArrowLeft } from "lucide-react";
import {
  Accordion,
  AccordionItem,
  AccordionTrigger,
  AccordionContent,
} from "@/components/ui/accordion";
import { SetLink } from "@/components/set-link";
import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import {
  useInfiniteQuery,
  useIsFetching,
  useQuery,
} from "@tanstack/react-query";
import { api, queryClient } from "@/lib/api";
import { DigToggle, DigSelectionError, useDigSelection } from "./dig-toggle";
import { dateLabel, labels, safeUrl } from "@/lib/format";
import type { Page, Person, PersonProfile, Role, Track } from "@/lib/types";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { ExternalLink, Failure } from "@/components/shared";
import { Portrait } from "@/components/artwork";
import { ReviewActions, type LibraryState } from "./library";
import { TrackPlaybackButton } from "./playback";
import { useDebounced } from "@/hooks/use-debounced";

type ProfileSection = "recommendations" | "collection" | "tracklists";
const profileSections = [
  ["recommendations", "Recommendations"],
  ["collection", "Collection"],
  ["tracklists", "Sets"],
] as const;
const profilePageSize = 20;
function ArtistGenreTags({ genres }: { genres: string[] }) {
  const container = useRef<HTMLDivElement>(null);
  const measurements = useRef<HTMLUListElement>(null);
  const [visible, setVisible] = useState(genres.length);
  useLayoutEffect(() => {
    const row = container.current!;
    const measure = measurements.current!;
    const update = () => {
      const items = Array.from(measure.children) as HTMLElement[];
      const gap = parseFloat(getComputedStyle(measure).columnGap) || 0;
      const widths = items
        .slice(0, genres.length)
        .map((item) => item.getBoundingClientRect().width);
      const available = row.clientWidth;
      let count = genres.length;
      while (count > 0) {
        const used = widths
          .slice(0, count)
          .reduce((sum, width) => sum + width, 0);
        const hidden = genres.length - count;
        const counter = hidden
          ? items[genres.length + hidden - 1].getBoundingClientRect().width
          : 0;
        if (
          used + gap * (count - 1 + Number(hidden > 0)) + counter <=
          available
        )
          break;
        count -= 1;
      }
      setVisible(count);
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(row);
    void document.fonts.ready.then(update);
    return () => observer.disconnect();
  }, [genres]);
  return (
    <div className="person-genres">
      <span className="text-muted-foreground">Genres:</span>
      <div className="person-genre-overflow" ref={container}>
        <ul className="profile-genre-tags" aria-label="Genres">
          {genres.slice(0, visible).map((genre) => (
            <Badge key={genre} variant="secondary" asChild>
              <li>{genre}</li>
            </Badge>
          ))}
          {visible < genres.length && (
            <Badge variant="secondary" asChild>
              <li
                title={genres.slice(visible).join(", ")}
                aria-label={genres.slice(visible).join(", ")}
              >
                +{genres.length - visible}
              </li>
            </Badge>
          )}
        </ul>
        <ul
          className="profile-genre-tags person-genre-measure"
          ref={measurements}
          aria-hidden="true"
        >
          {genres.map((genre) => (
            <Badge key={genre} variant="secondary" asChild>
              <li>{genre}</li>
            </Badge>
          ))}
          {genres.map((_, index) => (
            <Badge key={index} variant="secondary" asChild>
              <li>+{index + 1}</li>
            </Badge>
          ))}
        </ul>
      </div>
    </div>
  );
}
function GenreTagsSkeleton() {
  return (
    <ul className="profile-genre-tags" aria-hidden="true">
      {["w-10", "w-16", "w-8", "w-16"].map((width, index) => (
        <Badge key={index} variant="secondary" asChild>
          <li>
            <Skeleton className={`h-4 ${width}`} />
          </li>
        </Badge>
      ))}
    </ul>
  );
}
function PeopleSkeleton() {
  return (
    <div role="status" aria-label="Loading artists" className="people-loading">
      <span className="sr-only">Loading artists…</span>
      <div className="people-grid" aria-hidden="true">
        {Array.from({ length: 6 }, (_, index) => (
          <Card className="person-row person-affinity-card" key={index}>
            <Skeleton className="person-portrait person-card-image" />
            <div className="person-name w-full py-1">
              <Skeleton className="h-4 w-2/3 max-w-48" />
            </div>
            <Skeleton className="person-add size-8" />
            <div className="person-identity">
              <div className="profile-metadata person-metadata">
                {[0, 1, 2, 3].map((item) => (
                  <div key={item}>
                    <Skeleton className="my-1 h-3 w-20" />
                    <Skeleton className="my-1 h-3 w-8" />
                  </div>
                ))}
              </div>
            </div>
            <div className="person-preference">
              <ArtistAffinitiesSkeleton />
              <div className="person-genres" aria-hidden="true">
                <Skeleton className="h-3 w-12" />
                <div className="person-genre-overflow">
                  <GenreTagsSkeleton />
                </div>
              </div>
            </div>
          </Card>
        ))}
      </div>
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
          <div className="profile-genres">
            <Skeleton className="my-1 h-3 w-16" />
            <GenreTagsSkeleton />
          </div>
        </div>
        <div className="profile-controls" aria-hidden="true">
          <Skeleton className="my-1 h-3 w-28" />
          <ArtistAffinitiesSkeleton />
        </div>
      </header>
      <div
        role="status"
        aria-label="Loading artist profile"
        className="profile-sections"
      >
        <span className="sr-only">Loading artist profile…</span>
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
              {[0, 1].map((row) => (
                <Card
                  key={row}
                  className={`profile-item-card ${section === "tracklists" ? "" : `profile-track profile-${section === "recommendations" ? "recommendation" : "collection"}`}`}
                >
                  {section === "tracklists" ? (
                    <>
                      <Skeleton className="h-4 w-2/3" />
                      <Skeleton className="h-3 w-1/3" />
                    </>
                  ) : (
                    <>
                      <div className="profile-track-select">
                        <Skeleton className="size-16" />
                        <div className="space-y-2">
                          <Skeleton className="h-4 w-2/3" />
                          <Skeleton className="h-3 w-1/3" />
                        </div>
                      </div>
                      {section === "recommendations" && (
                        <>
                          <div className="review-actions flex shrink-0 gap-1">
                            {[0, 1, 2].map((action) => (
                              <Skeleton className="size-8" key={action} />
                            ))}
                          </div>
                          <div className="profile-dates profile-recommendation-dates">
                            <Skeleton className="h-3 w-32" />
                          </div>
                        </>
                      )}
                    </>
                  )}
                </Card>
              ))}
            </div>
          </div>
        ))}
      </div>
    </>
  );
}
function getProfile(id: number, role?: Role, offset = 0) {
  return api<PersonProfile>(
    `/api/people/${id}?${new URLSearchParams({ ...(role ? { role } : {}), limit: String(profilePageSize), offset: String(offset) })}`,
  );
}
function prefetchProfile(id?: number) {
  if (id)
    void queryClient.prefetchQuery({
      queryKey: ["people", id],
      queryFn: () => getProfile(id),
    });
}
function ProfileRows({
  id,
  role,
  section,
  initial,
  play,
  library,
  onRowHeight,
}: {
  id: number;
  role: Role;
  section: ProfileSection;
  initial: PersonProfile;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
  onRowHeight?: (height: number) => void;
}) {
  const query = useInfiniteQuery({
    queryKey: ["people", id, role, section],
    initialPageParam: 0,
    initialData: { pages: [initial], pageParams: [0] },
    queryFn: ({ pageParam }) => getProfile(id, role, pageParam),
    getNextPageParam: (last, _pages, offset) =>
      offset + profilePageSize < last[section].total
        ? offset + profilePageSize
        : undefined,
  });
  const scroll = useRef<HTMLDivElement>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const tracks = useMemo(
    () =>
      section === "tracklists"
        ? []
        : query.data.pages.flatMap((page) => page[section].items),
    [query.data, section],
  );
  useEffect(() => {
    if (tracks.length) void requestArtwork(tracks);
  }, [tracks]);
  useLayoutEffect(() => {
    if (!scroll.current || !onRowHeight) return;
    const cards = Array.from(
      scroll.current.querySelectorAll<HTMLElement>(".profile-track"),
    );
    // Measure content so the shared minimum can shrink again after a resize.
    const measure = () => {
      const heights = cards.map((card) => {
        const style = getComputedStyle(card);
        const height = (selector: string) =>
          card.querySelector(selector)?.getBoundingClientRect().height ?? 0;
        const content =
          section === "collection"
            ? height(".profile-collection-track")
            : Math.max(
                height(".profile-track-select"),
                height(".review-actions"),
              ) +
              height(".profile-recommendation-dates") +
              parseFloat(style.rowGap);
        return (
          content +
          parseFloat(style.paddingTop) +
          parseFloat(style.paddingBottom)
        );
      });
      onRowHeight(Math.max(0, ...heights));
    };
    const observer = new ResizeObserver(measure);
    cards.forEach((card) =>
      card
        .querySelectorAll(
          ".profile-collection-track, .profile-track-select, .profile-recommendation-dates, .review-actions",
        )
        .forEach((content) => observer.observe(content)),
    );
    measure();
    return () => observer.disconnect();
  }, [query.data, section, onRowHeight]);
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  useEffect(() => {
    if (!hasNextPage || isFetching || isError || !sentinel.current) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) void fetchNextPage();
      },
      { root: scroll.current?.closest("main"), rootMargin: "80px" },
    );
    observer.observe(sentinel.current);
    return () => observer.disconnect();
  }, [hasNextPage, isFetching, isError, fetchNextPage]);
  const savedCount = useRef(
    readLibraryLocation(`artist-${id}-${section}`).count ?? 0,
  );
  const loadedCount = query.data.pages.reduce(
    (count, page) => count + page[section].items.length,
    0,
  );
  useEffect(() => {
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
    loadedCount,
    hasNextPage,
    isFetching,
    isError,
    fetchNextPage,
  ]);
  const restoredScroll = useRef(false);
  useLayoutEffect(() => {
    if (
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
  }, [id, section, loadedCount, isFetching, hasNextPage]);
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
  }, [id, section, loadedCount]);
  const total = query.data.pages[0][section].total;
  let rows: ReactNode;
  if (section === "tracklists") {
    rows = query.data.pages
      .flatMap((page) => page.tracklists.items)
      .map((item, index) => (
        <Card key={`${item.url}-${index}`} className="profile-item-card">
          <SetLink item={item} />
        </Card>
      ));
  } else {
    rows = tracks.map((item) => (
      <Card
        key={item.track_id}
        className={`profile-item-card profile-track ${section === "recommendations" ? "profile-recommendation" : "profile-collection"}`}
      >
        {section === "recommendations" ? (
          <TrackPlaybackButton
            track={item}
            position={0}
            artwork
            onPlay={() => play(item, tracks)}
          >
            <TrackTitle track={item} />
          </TrackPlaybackButton>
        ) : (
          <div className="profile-collection-track">
            <div className="profile-collection-details">
              <TrackPlaybackButton
                track={item}
                position={0}
                artwork
                onPlay={() => play(item, tracks)}
              >
                <TrackTitle track={item} />
              </TrackPlaybackButton>
              <dl className="profile-dates profile-collection-activity">
                {item.play_count != null && (
                  <div>
                    <dt>Plays:</dt>
                    <dd>{item.play_count}</dd>
                  </div>
                )}
                {item.last_played && (
                  <div>
                    <dt>Last played:</dt>
                    <dd>{dateLabel(item.last_played)}</dd>
                  </div>
                )}
                {item.date_added && (
                  <div>
                    <dt>Added:</dt>
                    <dd>{dateLabel(item.date_added)}</dd>
                  </div>
                )}
              </dl>
            </div>
            <dl className="profile-metadata profile-collection-metadata">
              {(
                [
                  ["Genre", item.genre],
                  ["BPM", item.bpm || null],
                  ["Key", item.musical_key],
                ] as const
              )
                .filter(
                  ([, value]) =>
                    value !== null && value !== undefined && value !== "",
                )
                .map(([label, value]) => (
                  <div key={label}>
                    <dt>{label}:</dt>
                    <dd>
                      {label === "Genre" ? (
                        <ul className="profile-genre-tags" aria-label="Genre">
                          <Badge variant="secondary" asChild>
                            <li>{value}</li>
                          </Badge>
                        </ul>
                      ) : (
                        value
                      )}
                    </dd>
                  </div>
                ))}
            </dl>
          </div>
        )}
        {section === "recommendations" && (
          <>
            <dl className="profile-dates profile-recommendation-dates">
              {[
                ["Recommended", item.recommended_at],
                ["Reviewed", item.reviewed_at],
              ]
                .filter(([, value]) => value)
                .map(([label, value]) => (
                  <div
                    key={label}
                    className={
                      label === "Reviewed" ? "profile-reviewed-date" : undefined
                    }
                  >
                    <dt>{label}:</dt>
                    <dd>
                      {value ? (
                        <time dateTime={value}>{dateLabel(value)}</time>
                      ) : (
                        "—"
                      )}
                    </dd>
                  </div>
                ))}
            </dl>
            <ReviewActions track={item} library={library} />
            {item.verdict && (
              <span className="sr-only">{labels[item.verdict]}</span>
            )}
          </>
        )}
      </Card>
    ));
  }
  return (
    <div
      ref={scroll}
      className="profile-rows"
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to tooltip text or a scrollable region.
      tabIndex={total ? 0 : undefined}
      role="region"
      aria-label={profileSections.find(([key]) => key === section)?.[1]}
    >
      {!total && (
        <p className="py-4 text-sm text-muted-foreground">
          {section === "recommendations"
            ? "No recommendations or reviewed tracks."
            : section === "collection"
              ? "No tracks in your collection."
              : "No sets yet."}
        </p>
      )}
      {rows}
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
      {hasNextPage && (
        <div ref={sentinel} className="py-3">
          <Button
            variant="ghost"
            disabled={isFetching}
            onClick={() => void fetchNextPage()}
          >
            {isFetching ? "Loading…" : "Load more"}
          </Button>
        </div>
      )}
    </div>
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
    const profile = query.data;
    const ready = expanded.every((section) => {
      const key = section as ProfileSection;
      const target = Math.min(
        readLibraryLocation(`artist-${id}-${key}`).count ?? 0,
        profile[key].total,
      );
      const data = queryClient.getQueryData<{ pages: PersonProfile[] }>([
        "people",
        id,
        profile.role,
        key,
      ]);
      return (
        !target ||
        (data?.pages.reduce(
          (count, page) => count + page[key].items.length,
          0,
        ) ?? 0) >= target
      );
    });
    if (!ready) return;
    let nextFrame: number;
    const frame = requestAnimationFrame(() => {
      nextFrame = requestAnimationFrame(() => {
        if (queryClient.isFetching({ queryKey: ["people", id] })) return;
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
  const [recommendationHeight, setRecommendationHeight] = useState(0);
  const [collectionHeight, setCollectionHeight] = useState(0);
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
  const biography = person?.artwork?.find((image) => image.biography);
  const profileLinks =
    person?.artwork?.filter((image) => safeUrl(image.profile_url)) ?? [];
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
              aria-label={`Open ${person?.name} in ${label}`}
            >
              <ProviderIcon provider={image.provider ?? ""} />
            </ExternalLink>
          </Button>
        );
      })}
    </div>
  ) : null;
  const biographyTitle = useRef<HTMLHeadingElement>(null);
  const renderProfileFacts = () =>
    person && (
      <div className="profile-facts">
        <h2 className="text-sm font-semibold">Reviews</h2>
        <dl className="profile-metadata profile-person-metadata">
          {[
            ["Liked", person.liked_tracks ?? 0],
            ["Skipped", person.skipped_tracks ?? 0],
            ["Disliked", person.disliked_tracks ?? 0],
          ].map(([label, value]) => (
            <div key={label}>
              <dt>{label}:</dt>
              <dd>{value}</dd>
            </div>
          ))}
          {person.search_waits?.map((wait) => (
            <div key={wait.source}>
              <dt>
                Cooldown until
                {(person.search_waits?.length ?? 0) > 1 && ` (${wait.source})`}:
              </dt>
              <dd>
                <time
                  dateTime={wait.until}
                  title={`${wait.source}: ${new Date(wait.until).toLocaleDateString("en-GB")}`}
                >
                  {new Date(wait.until).toLocaleDateString("en-GB", {
                    day: "numeric",
                    month: "short",
                  })}
                </time>
              </dd>
            </div>
          ))}
        </dl>
      </div>
    );
  const renderProfileDetails = () =>
    person &&
    (biography?.biography || !!person.genre_tags?.length) && (
      <div className="profile-details">
        {biography?.biography && (
          <div className="profile-biography space-y-2 max-w-prose">
            <h2 className="text-sm font-semibold">Bio</h2>
            <p className="line-clamp-3 min-[851px]:line-clamp-4 text-sm text-muted-foreground leading-relaxed">
              {biography.biography}
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <Dialog>
                <DialogTrigger asChild>
                  <Button variant="link" size="sm" className="h-auto p-0">
                    Read more
                  </Button>
                </DialogTrigger>
                <DialogContent
                  onOpenAutoFocus={(event) => {
                    event.preventDefault();
                    biographyTitle.current?.focus();
                  }}
                >
                  <DialogHeader>
                    <DialogTitle ref={biographyTitle} tabIndex={-1}>
                      Bio of {person.name}
                    </DialogTitle>
                    <DialogDescription className="sr-only">
                      Biography of {person.name}.
                    </DialogDescription>
                  </DialogHeader>
                  <div className="max-h-[60dvh] overflow-y-auto space-y-4 text-sm leading-relaxed">
                    {biography.biography
                      .split("\n\n")
                      .map((paragraph, index) => (
                        <p key={index}>{paragraph}</p>
                      ))}
                  </div>
                </DialogContent>
              </Dialog>
            </div>
          </div>
        )}
        {!!person.genre_tags?.length && (
          <section className="profile-genres" aria-label="Genres">
            <h2 className="text-sm font-semibold">Genres</h2>
            <ul className="profile-genre-tags">
              {person.genre_tags.map((genre) => (
                <Badge key={genre} variant="secondary" asChild>
                  <li>{genre}</li>
                </Badge>
              ))}
            </ul>
          </section>
        )}
      </div>
    );
  return (
    <div className="person-profile">
      {query.error && !person && (
        <Button variant="ghost" aria-label="Back" onClick={onBack}>
          <ArrowLeft />
          Back
        </Button>
      )}
      {query.isPending ? (
        <ProfileSkeleton onBack={onBack} person={summary} />
      ) : query.error && !person ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        person && (
          <>
            {query.error && (
              <Failure error={query.error} retry={() => void query.refetch()} />
            )}
            <header
              className={`profile-heading${biography?.biography || person.genre_tags?.length ? "" : " profile-heading-no-bio"}`}
            >
              <DigToggle
                person={{
                  name: person.name,
                  person_id: person.person_id,
                  artwork: person.artwork,
                  profile_url: person.profile_url,
                }}
                selection={digSelection}
                className="profile-dig-toggle"
              />
              <div className="profile-portrait">
                <Portrait person={person} className="profile-hero-image" />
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
                    {person.name}
                  </h1>
                </div>
              </div>
              {renderProfileDetails()}
              {renderProfileFacts()}
              <div className="profile-controls">
                <h2 className="text-sm font-semibold">Trust Settings</h2>
                <ArtistAffinities personId={id} initial={person.affinities} />
              </div>
            </header>
            <DigSelectionError selection={digSelection} />
            <Accordion
              className="profile-sections"
              style={
                {
                  "--profile-track-height": `${Math.max(recommendationHeight, collectionHeight)}px`,
                } as CSSProperties
              }
              type="multiple"
              value={expanded}
              onValueChange={(sections) => {
                setExpanded(sections);
                saveLibraryLocation(`artist-${id}`, { sections });
              }}
            >
              {profileSections.map(([section, title]) => (
                <AccordionItem
                  value={section}
                  key={section}
                  className={`profile-section profile-section-${section}`}
                >
                  <AccordionTrigger className="px-1 text-base font-semibold">
                    <span className="flex items-baseline gap-3">
                      {title}
                      <span className="text-sm font-normal text-muted-foreground">
                        {person[section].total}
                      </span>
                    </span>
                  </AccordionTrigger>
                  <AccordionContent className="pb-0">
                    <ProfileRows
                      id={id}
                      role={person.role}
                      section={section}
                      initial={person}
                      play={play}
                      library={library}
                      onRowHeight={
                        section === "recommendations"
                          ? setRecommendationHeight
                          : section === "collection"
                            ? setCollectionHeight
                            : undefined
                      }
                    />
                  </AccordionContent>
                </AccordionItem>
              ))}
            </Accordion>
          </>
        )
      )}
    </div>
  );
}
export function People({
  personId,
  searchText,
  onProfile,
  play,
  library,
}: {
  personId?: number;
  searchText: string;
  onProfile: (id?: number) => void;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
}) {
  const digSelection = useDigSelection();
  const search = useDebounced(searchText.trim());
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
    queryKey: ["people", "dj", search],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      api<Page<Person>>(
        `/api/people?${new URLSearchParams({ role: "dj", search, offset: String(pageParam), limit: "30" })}`,
      ),
    getNextPageParam: (last, _pages, offset) =>
      last.items.length && offset + last.items.length < last.total
        ? offset + last.items.length
        : undefined,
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
  useEffect(() => {
    const sentinel = more.current;
    if (personId || !sentinel || !hasNextPage || isFetching || isError) return;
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
  }, [personId, hasNextPage, isFetching, isError, fetchNextPage]);
  useLayoutEffect(() => {
    const state = restoration.current;
    if (personId || query.isPending || state.done || isFetching || isError)
      return;
    const matching = (state.saved.search ?? "").trim() === search;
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
  }, [personId, people.length]);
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
      {query.isPending ? (
        <PeopleSkeleton />
      ) : query.error && !query.data ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        <>
          {!people.length && (
            <p>
              {search
                ? "No artists match your search."
                : "No artists yet. Sync your collection to get started."}
            </p>
          )}
          <div className="people-grid" aria-label="Artists">
            {people.map((person) => (
              <Card
                role="article"
                key={person.person_id || person.name}
                className={"person-row person-affinity-card"}
              >
                <Portrait
                  person={person}
                  className="person-portrait person-card-image"
                />
                <Button
                  variant="link"
                  className="person-name h-auto justify-start whitespace-normal p-0 text-left text-base font-semibold text-foreground"
                  onClick={() => onProfile(person.person_id)}
                  onPointerEnter={() => prefetchProfile(person.person_id)}
                  onFocus={() => prefetchProfile(person.person_id)}
                >
                  {person.name}
                </Button>
                <DigToggle
                  person={person}
                  selection={digSelection}
                  className="person-add"
                />
                <div className="person-identity">
                  <dl className="profile-metadata person-metadata">
                    {[
                      ["Collection", person.collection_tracks ?? 0],
                      ["Sets", person.tracklists ?? 0],
                      ["Liked", person.liked_tracks ?? 0],
                    ].map(([label, value]) => (
                      <div key={label}>
                        <dt>{label}:</dt>
                        <dd>{value}</dd>
                      </div>
                    ))}
                    {person.search_waits?.map((wait) => (
                      <div className="person-search" key={wait.source}>
                        <dt>Cooldown until:</dt>
                        <dd>
                          <time
                            dateTime={wait.until}
                            title={`${wait.source}: ${new Date(wait.until).toLocaleDateString("en-GB")}`}
                          >
                            {new Date(wait.until).toLocaleDateString("en-GB", {
                              day: "numeric",
                              month: "short",
                            })}
                          </time>
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
                <div className="person-preference">
                  <ArtistAffinities
                    personId={person.person_id!}
                    initial={person.affinities}
                  />
                  {!!person.genre_tags?.length && (
                    <ArtistGenreTags genres={person.genre_tags} />
                  )}
                </div>
              </Card>
            ))}
          </div>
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
              aria-label="Loading more artists"
            >
              {isFetching && !query.error && (
                <p className="text-sm text-muted-foreground">
                  Loading more artists…
                </p>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

import { Badge } from "@/components/ui/badge";
import { ArtistAffinities } from "@/components/artist-affinities";
import { requestArtwork } from "@/features/artwork-loader";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import "./people-loading.css";
import { TrackTitle } from "@/components/track-title";
import { ArrowLeft, ArrowUpRight } from "lucide-react";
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
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api, json, queryClient } from "@/lib/api";
import { DigToggle, DigSelectionError, useDigSelection } from "./dig-toggle";
import { dateLabel, labels, safeUrl } from "@/lib/format";
import type {
  Page,
  Person,
  PersonProfile,
  Preference,
  Role,
  Track,
} from "@/lib/types";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Choice, ExternalLink, Failure } from "@/components/shared";
import { Portrait } from "@/components/artwork";
import { ReviewActions, type LibraryState } from "./library";
import { TrackPlaybackButton } from "./playback";
import { useDebounced } from "@/hooks/use-debounced";

export const preferenceLevels = [
  ["block", "Block"],
  ["less", "Less"],
  ["", "Neutral"],
  ["more", "More"],
  ["favourite", "Favourite"],
] as const;
export function preferenceRequest(
  name: string,
  role: Role,
  value: string,
): [string, RequestInit] {
  if (!preferenceLevels.some(([key]) => key === value))
    throw new Error("Choose a valid priority.");
  return value
    ? ["/api/prefs", json("PUT", { name, role, preference: value })]
    : [
        `/api/prefs?${new URLSearchParams({ name, role })}`,
        { method: "DELETE" },
      ];
}
function PreferenceControl({
  name,
  role,
  initial,
  scope,
  onSaved,
  describedBy,
}: {
  name: string;
  role: Role;
  initial?: string | null;
  scope?: string;
  onSaved?: () => void;
  describedBy?: string;
}) {
  const [value, setValue] = useState(initial || ""),
    [busy, setBusy] = useState(false),
    [uncertain, setUncertain] = useState(false),
    [legacy, setLegacy] = useState(scope === "all_credits");
  const saved = useQuery({
    queryKey: ["prefs"],
    queryFn: () => api<Preference[]>("/api/prefs"),
    enabled: initial === undefined,
    staleTime: 0,
  });
  const current =
    initial === undefined
      ? saved.data?.find((item) => item.name === name && item.role === role)
          ?.preference || ""
      : value;
  async function change(next: string) {
    setBusy(true);
    setValue(next);
    try {
      await api(...preferenceRequest(name, role, next));
      setLegacy(false);
      await queryClient.invalidateQueries({ queryKey: ["prefs"] });
      void queryClient.invalidateQueries({ queryKey: ["people"] });
      onSaved?.();
    } catch {
      try {
        const rows = await api<Preference[]>("/api/prefs");
        setValue(
          rows.find((item) => item.name === name && item.role === role)
            ?.preference || "",
        );
        queryClient.setQueryData(["prefs"], rows);
      } catch {
        setUncertain(true);
      }
    } finally {
      setBusy(false);
    }
  }
  return (
    <Choice
      label={`${name}: ${role === "dj" ? "DJ" : role} priority`}
      aria-describedby={describedBy}
      value={current}
      options={preferenceLevels}
      disabled={busy || uncertain || (initial === undefined && saved.isPending)}
      help={
        legacy
          ? "Legacy priority applies to all production credits. Changing it scopes it to original productions."
          : undefined
      }
      onChange={(next) => void change(next)}
    />
  );
}
export function PreferenceDialog({ name, role }: { name: string; role: Role }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button
          variant="link"
          className="h-auto p-0 text-foreground"
          aria-label={`Adjust ${name}: ${role === "dj" ? "DJ" : role} priority`}
        >
          {name}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{name}</DialogTitle>
          <DialogDescription>
            {role === "dj" ? "DJ" : role} priority. Changes apply only to this
            role.
          </DialogDescription>
        </DialogHeader>
        <PreferenceControl
          name={name}
          role={role}
          onSaved={() => setOpen(false)}
        />
      </DialogContent>
    </Dialog>
  );
}
type ProfileSection = "recommendations" | "collection" | "tracklists";
const profileSections = [
  ["recommendations", "Recommendations"],
  ["collection", "Collection"],
  ["tracklists", "Sets"],
] as const;
const profilePageSize = 20;
function TrustSkeleton() {
  return (
    <div className="artist-affinities" aria-hidden="true">
      {[0, 1].map((row) => (
        <div className="artist-affinity" key={row}>
          <Skeleton className="h-3 w-16" />
          <Skeleton className="size-8" />
          <Skeleton className="h-3 w-full" />
          <Skeleton className="size-8" />
        </div>
      ))}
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
              <TrustSkeleton />
              <GenreTagsSkeleton />
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
function ProfileSkeleton({ onBack }: { onBack: () => void }) {
  return (
    <>
      <header className="profile-heading profile-loading">
        <div className="profile-portrait">
          <Skeleton className="profile-hero-image" />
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
            className="profile-hero-identity w-full space-y-3"
            aria-hidden="true"
          >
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
          <div className="profile-links">
            <Skeleton className="h-8 w-20" />
            <Skeleton className="h-8 w-24" />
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
          <TrustSkeleton />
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
  onBack,
  play,
  library,
  digSelection,
}: {
  id: number;
  onBack: () => void;
  play: (track: Track, items: Track[]) => void;
  library: LibraryState;
  digSelection: ReturnType<typeof useDigSelection>;
}) {
  const query = useQuery({
    queryKey: ["people", id],
    queryFn: () => getProfile(id),
  });
  const [expanded, setExpanded] = useState([
    "recommendations",
    "collection",
    "tracklists",
  ]);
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
      {profileLinks.map((image) => (
        <ExternalLink
          key={image.provider}
          href={image.profile_url}
          className={buttonVariants({ variant: "secondary", size: "sm" })}
        >
          {image.provider_label || image.provider}
          <ArrowUpRight />
        </ExternalLink>
      ))}
    </div>
  ) : null;
  const biographyTitle = useRef<HTMLHeadingElement>(null);
  return (
    <div className="person-profile">
      {query.error && (
        <Button variant="ghost" aria-label="Back" onClick={onBack}>
          <ArrowLeft />
          Back
        </Button>
      )}
      {query.isPending ? (
        <ProfileSkeleton onBack={onBack} />
      ) : query.error ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        person && (
          <>
            <header
              className={`profile-heading${biography?.biography ? "" : " profile-heading-no-bio"}`}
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
                  <h1 id="person-heading" className="min-w-0 break-words">
                    {person.name}
                  </h1>
                </div>
                {!biography?.biography && profiles}
              </div>
              {biography?.biography && (
                <div className="profile-details">
                  <div className="profile-biography space-y-2 max-w-prose">
                    <h2 className="text-sm font-semibold">Bio</h2>
                    <p className="line-clamp-3 min-[851px]:line-clamp-4 text-sm text-muted-foreground leading-relaxed">
                      {biography.biography}
                    </p>
                    <div className="flex flex-wrap items-center gap-3">
                      <Dialog>
                        <DialogTrigger asChild>
                          <Button
                            variant="link"
                            size="sm"
                            className="h-auto p-0"
                          >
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
                  {profiles}
                </div>
              )}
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
                        {(person.search_waits?.length ?? 0) > 1 &&
                          ` (${wait.source})`}
                        :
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
              <div className="profile-controls">
                <h2 className="text-sm font-semibold">Trust Settings</h2>
                {person.artist_mode && (
                  <ArtistAffinities personId={id} initial={person.affinities} />
                )}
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
              onValueChange={setExpanded}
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
  const listScroll = useRef(0);
  const more = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    listScroll.current = 0;
    const main = document.querySelector("main");
    if (main) main.scrollTop = 0;
  }, [search]);
  useLayoutEffect(() => {
    const main = document.querySelector("main");
    if (!main) return;
    main.scrollTop = personId ? 0 : listScroll.current;
    if (personId) return;
    const remember = () => {
      listScroll.current = main.scrollTop;
    };
    main.addEventListener("scroll", remember);
    return () => main.removeEventListener("scroll", remember);
  }, [personId]);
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
  if (personId)
    return (
      <Profile
        key={personId}
        id={personId}
        onBack={() => onProfile()}
        play={play}
        library={library}
        digSelection={digSelection}
      />
    );
  return (
    <div className="people-directory flex flex-col gap-6">
      <p id="people-priority-help" className="sr-only">
        {people.some((person) => person.artist_mode)
          ? "Producer and Selector trust summaries use collection, listening and reviews. Changes adjust only the selected role."
          : "DJ priority influences digs and recommendations. Neutral applies no boost or penalty."}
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
                className={`person-row ${person.artist_mode ? "person-affinity-card" : ""}`}
              >
                <Portrait
                  person={person}
                  className="person-portrait person-card-image"
                />
                <Button
                  variant="link"
                  className="person-name h-auto justify-start whitespace-normal p-0 text-left text-base font-semibold text-foreground"
                  onClick={() => onProfile(person.person_id)}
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
                  {person.artist_mode && person.person_id ? (
                    <ArtistAffinities
                      personId={person.person_id}
                      initial={person.affinities}
                    />
                  ) : (
                    <>
                      <span className="text-xs font-medium">DJ priority</span>
                      <PreferenceControl
                        key={`${person.name}:${person.preference}`}
                        name={person.name}
                        role="dj"
                        initial={person.preference || ""}
                        scope={person.preference_scope}
                        describedBy="people-priority-help"
                      />
                    </>
                  )}
                  {!!person.genre_tags?.length && (
                    <ul className="profile-genre-tags" aria-label="Genres">
                      {person.genre_tags.map((genre) => (
                        <Badge key={genre} variant="secondary" asChild>
                          <li>{genre}</li>
                        </Badge>
                      ))}
                    </ul>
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

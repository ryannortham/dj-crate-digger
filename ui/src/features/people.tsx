import { requestArtwork } from "@/features/artwork-loader";
import { Card } from "@/components/ui/card";
import { TrackTitle } from "@/components/track-title";
import {
  ArrowLeft,
  ArrowUpRight,
  ThumbsUp,
  ThumbsDown,
  SkipForward,
} from "lucide-react";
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
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, json, queryClient } from "@/lib/api";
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
import { Choice, ExternalLink, Failure, Loading } from "@/components/shared";
import { Cover, Portrait } from "@/components/artwork";

export const preferenceLevels = [
  ["block", "Block"],
  ["less", "Less"],
  ["", "Normal"],
  ["more", "More"],
  ["favourite", "Favourite"],
] as const;
export function preferenceRequest(
  name: string,
  role: Role,
  value: string,
): [string, RequestInit] {
  if (!preferenceLevels.some(([key]) => key === value))
    throw new Error("Choose a valid preference.");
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
}: {
  name: string;
  role: Role;
  initial?: string | null;
  scope?: string;
  onSaved?: () => void;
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
      toast.success(
        `${name}: ${role === "dj" ? "DJ" : role} preference saved.`,
      );
      onSaved?.();
    } catch (error) {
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
      toast.error((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Choice
      label={`${name}: ${role === "dj" ? "DJ" : role} preference`}
      value={current}
      options={preferenceLevels}
      disabled={busy || uncertain || (initial === undefined && saved.isPending)}
      help={
        legacy
          ? "Legacy preference applies to all production credits. Changing it scopes it to original productions."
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
          aria-label={`Adjust ${name}: ${role === "dj" ? "DJ" : role} preference`}
        >
          {name}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{name}</DialogTitle>
          <DialogDescription>
            {role === "dj" ? "DJ" : role} preference. Changes apply only to this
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
function evidence(person: Person | PersonProfile) {
  const sets =
    typeof person.tracklists === "number"
      ? person.tracklists
      : person.tracklists?.total || 0;
  return person.role === "dj"
    ? `${person.collection_tracks || 0} collection tracks${person.owned_productions ? ` · ${person.owned_productions} original productions` : ""}${person.owned_remixes ? ` · ${person.owned_remixes} remixes / edits` : ""} · ${sets ? `${sets} known sets · ${person.liked_tracks || 0} liked tracks in their sets` : "No sets fetched yet"}`
    : `${person.liked_tracks || 0} liked tracks · ${person.owned_tracks || 0} in your collection · ${sets} tracklists`;
}
function Paging({
  offset,
  total,
  limit,
  onChange,
}: {
  offset: number;
  total: number;
  limit: number;
  onChange: (offset: number) => void;
}) {
  return (
    <div className="paging flex items-center gap-4 py-5">
      <Button
        variant="outline"
        onClick={() => onChange(Math.max(0, offset - limit))}
        disabled={!offset}
      >
        Previous
      </Button>
      <span className="text-sm text-muted-foreground">
        {total
          ? `${offset + 1}–${Math.min(offset + limit, total)} of ${total}`
          : "No results"}
      </span>
      <Button
        variant="outline"
        disabled={offset + limit >= total}
        onClick={() => onChange(offset + limit)}
      >
        Next
      </Button>
    </div>
  );
}
type ProfileSection = "reviews" | "collection" | "tracklists";
const profileSections = [
  ["reviews", "Reviews"],
  ["collection", "Collection"],
  ["tracklists", "Sets"],
] as const;
const profilePageSize = 20;
function getProfile(id: number, role: Role, offset = 0) {
  return api<PersonProfile>(
    `/api/people/${id}?${new URLSearchParams({ role, limit: String(profilePageSize), offset: String(offset) })}`,
  );
}
function ProfileRows({
  id,
  role,
  section,
  initial,
  play,
}: {
  id: number;
  role: Role;
  section: ProfileSection;
  initial: PersonProfile;
  play: (track: Track, items: Track[]) => void;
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
    rows = query.data.pages
      .flatMap((page) => page[section].items)
      .map((item) => (
        <Card key={item.track_id} className="profile-item-card profile-track">
          {section === "reviews" ? (
            <Button
              variant="ghost"
              className="profile-track-select"
              aria-label={`Play ${item.title}`}
              onClick={() =>
                play(
                  item,
                  query.data.pages.flatMap((page) => page.reviews.items),
                )
              }
            >
              <Cover track={item} className="row-cover" />
              <TrackTitle track={item} />
            </Button>
          ) : (
            <div className="profile-collection-track">
              <TrackTitle track={item} />
              <dl className="profile-metadata">
                {(
                  [
                    ["BPM", item.bpm || null],
                    ["Key", item.musical_key],
                    ["Genre", item.genre],
                    ["Rating", item.rating ? `${item.rating}/5` : null],
                    ["Plays", item.play_count ?? null],
                  ] as const
                )
                  .filter(
                    ([, value]) =>
                      value !== null && value !== undefined && value !== "",
                  )
                  .map(([label, value]) => (
                    <div key={label}>
                      <dt>{label}:</dt>
                      <dd>{value}</dd>
                    </div>
                  ))}
              </dl>
              {(item.date_added || item.last_played) && (
                <dl className="profile-dates">
                  {item.date_added && (
                    <div>
                      <dt>Added:</dt>
                      <dd>{dateLabel(item.date_added)}</dd>
                    </div>
                  )}
                  {item.last_played && (
                    <div>
                      <dt>Last played:</dt>
                      <dd>{dateLabel(item.last_played)}</dd>
                    </div>
                  )}
                </dl>
              )}
            </div>
          )}
          {section === "reviews" && (
            <div className="profile-review text-sm text-muted-foreground">
              {item.reviewed_at && (
                <span className="profile-date">
                  <span>Reviewed:</span>
                  <time dateTime={item.reviewed_at}>
                    {dateLabel(item.reviewed_at)}
                  </time>
                </span>
              )}
              <span className="profile-verdict" data-verdict={item.verdict}>
                {item.verdict === "up" ? (
                  <ThumbsUp />
                ) : item.verdict === "down" ? (
                  <ThumbsDown />
                ) : (
                  <SkipForward />
                )}
                {item.verdict && labels[item.verdict]}
              </span>
            </div>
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
          {section === "reviews"
            ? "No reviews yet."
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
  role,
  onBack,
  play,
}: {
  id: number;
  role: Role;
  onBack: () => void;
  play: (track: Track, items: Track[]) => void;
}) {
  const query = useQuery({
    queryKey: ["people", id, role],
    queryFn: () => getProfile(id, role),
  });
  const [expanded, setExpanded] = useState([
    "reviews",
    "collection",
    "tracklists",
  ]);
  const person = query.data;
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
  const biographyTitle = useRef<HTMLHeadingElement>(null);
  return (
    <div className="person-profile">
      {(query.isPending || query.error) && (
        <Button variant="ghost" aria-label="Back to people" onClick={onBack}>
          <ArrowLeft />
          People
        </Button>
      )}
      {query.isPending ? (
        <Loading />
      ) : query.error ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        person && (
          <>
            <header className="profile-heading">
              <Portrait person={person} className="profile-hero-image" />
              <Button
                variant="ghost"
                size="icon"
                className="profile-back"
                aria-label="Back to people"
                tooltip="Back to people"
                onClick={onBack}
              >
                <ArrowLeft />
              </Button>
              <div className="profile-hero-identity">
                <h1 id="person-heading">{person.name}</h1>
              </div>
              <div className="profile-details">
                {biography?.biography && (
                  <div className="profile-biography space-y-2 max-w-prose">
                    <h2 className="text-sm font-semibold">About</h2>
                    <p className="line-clamp-3 text-sm text-muted-foreground leading-relaxed">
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
                              About {person.name}
                            </DialogTitle>
                            <DialogDescription>
                              {biography.biography_source
                                ? `${biography.biography_source} · `
                                : ""}
                              {biography.provider_label || biography.provider}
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
                      <span className="text-xs text-muted-foreground">
                        {biography.biography_source
                          ? `${biography.biography_source} · `
                          : ""}
                        {biography.provider_label || biography.provider}
                      </span>
                    </div>
                  </div>
                )}
                <div className="profile-links">
                  {person.artwork?.some((image) =>
                    safeUrl(image.profile_url),
                  ) && (
                    <span className="text-sm text-muted-foreground">
                      Profiles
                    </span>
                  )}
                  {person.artwork
                    ?.filter((image) => safeUrl(image.profile_url))
                    .map((image) => (
                      <ExternalLink
                        key={image.provider}
                        href={image.profile_url}
                        className={buttonVariants({
                          variant: "secondary",
                          size: "sm",
                        })}
                      >
                        {image.provider_label || image.provider}
                        <ArrowUpRight />
                      </ExternalLink>
                    ))}
                </div>
              </div>
            </header>
            <Accordion
              className="profile-sections"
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
                      role={role}
                      section={section}
                      initial={person}
                      play={play}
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
  onProfile,
  play,
}: {
  personId?: number;
  onProfile: (id?: number) => void;
  play: (track: Track, items: Track[]) => void;
}) {
  const [offset, setOffset] = useState(0);
  const listScroll = useRef(0);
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
  const query = useQuery({
    queryKey: ["people", "dj", offset],
    queryFn: () =>
      api<Page<Person>>(
        `/api/people?${new URLSearchParams({ role: "dj", offset: String(offset), limit: "30" })}`,
      ),
    enabled: !personId,
  });
  if (personId)
    return (
      <Profile
        key={personId}
        id={personId}
        role="dj"
        onBack={() => onProfile()}
        play={play}
      />
    );
  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        Everyone credited in your collection, plus people from known sets and
        your preferences. Ordered by liked tracks, collection credits and known
        sets.
      </p>
      {query.isPending ? (
        <Loading />
      ) : query.error ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        <>
          {!query.data.items.length && (
            <p>No people yet. Sync your collection to get started.</p>
          )}
          {query.data.items.map((person) => (
            <article
              key={person.person_id || person.name}
              className="person-row"
            >
              <div className="person-identity">
                <Button
                  variant="link"
                  className="h-auto justify-start whitespace-normal p-0 text-left text-base text-foreground"
                  onClick={() => onProfile(person.person_id)}
                >
                  {person.name}
                </Button>
                <p className="mt-1 text-sm text-muted-foreground">
                  {evidence({ ...person, role: "dj" })}
                </p>
                {person.search_waits?.map((wait) => (
                  <p
                    key={wait.source}
                    className="text-xs text-muted-foreground"
                  >
                    {wait.source}: next automatic search after{" "}
                    {new Date(wait.until).toLocaleString("en-GB")}
                  </p>
                ))}
              </div>
              <PreferenceControl
                key={`${person.name}:${person.preference}`}
                name={person.name}
                role="dj"
                initial={person.preference || ""}
                scope={person.preference_scope}
              />
            </article>
          ))}
          <Paging
            offset={offset}
            total={query.data.total}
            limit={query.data.limit || 30}
            onChange={setOffset}
          />
        </>
      )}
    </div>
  );
}

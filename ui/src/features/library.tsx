import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Heart, SkipForward, ThumbsDown } from "lucide-react";
import { toast } from "sonner";
import { api, json, queryClient } from "@/lib/api";
import { dateLabel, queueNotice } from "@/lib/format";
import type { Queue, Track, Verdict, View } from "@/lib/types";
import { Button } from "@/components/ui/button";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Cover, Portrait } from "@/components/artwork";
import { Choice, ExternalLink, Failure, Loading } from "@/components/shared";
import { PreferenceDialog } from "./people";

export async function saveReview(id: number, verdict: Verdict | "clear") {
  const expected = verdict === "clear" ? null : verdict;
  try {
    await api(`/api/tracks/${id}/review`, json("POST", { verdict }));
    return { verdict: expected, saved: true, unknown: false };
  } catch {
    try {
      const track = await api<Track>(`/api/tracks/${id}`);
      return {
        verdict: track.review ?? null,
        saved: (track.review ?? null) === expected,
        unknown: false,
      };
    } catch {
      return { verdict: null, saved: false, unknown: true };
    }
  }
}
function randomId() {
  return (
    crypto.randomUUID?.() ||
    `${Date.now()}-${Math.random().toString(36).slice(2)}`
  );
}
function sessionId() {
  try {
    const key = "crate-digger-presentation-session";
    let value = sessionStorage.getItem(key);
    if (!value) {
      value = randomId();
      sessionStorage.setItem(key, value);
    }
    return value;
  } catch {
    return randomId();
  }
}
const presentationSession = sessionId();
export function useLibrary(view: View) {
  const [tracks, setTracks] = useState<Track[]>([]),
    [selectedId, setSelected] = useState<number | null>(null),
    [queue, setQueue] = useState<Queue | null>(null),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [hasMore, setHasMore] = useState(false),
    [appending, setAppending] = useState(false),
    [filter, setFilter] = useState("");
  const [pending, setPending] = useState(new Set<number>()),
    [uncertain, setUncertain] = useState(new Set<number>());
  const ticket = useRef(0),
    fetching = useRef(false),
    records = useRef(tracks),
    locks = useRef(new Set<number>());
  records.current = tracks;
  const load = useCallback(
    async (append = false) => {
      if (!["queue", "reviewed"].includes(view)) return;
      if (append && fetching.current) return;
      const version = ++ticket.current;
      fetching.current = true;
      setAppending(append);
      if (!append) setHasMore(false);
      setLoading(true);
      setError("");
      try {
        const offset =
          append && view === "reviewed" ? records.current.length : 0;
        const options =
          view === "queue"
            ? { headers: { "X-Presentation-Session": presentationSession } }
            : {};
        const data = await api<Queue>(
          view === "reviewed"
            ? `/api/tracks/reviewed?limit=50&offset=${offset}&${new URLSearchParams(filter ? { verdict: filter } : {})}`
            : `/api/queue?limit=50&offset=${offset}`,
          options,
        );
        if (version !== ticket.current) return;
        const existing = new Set(
          records.current.map((track) => track.track_id),
        );
        let scanned = offset + data.items.length;
        let exhausted = !data.items.length;
        if (append && view === "queue")
          while (
            data.items.filter((track) => !existing.has(track.track_id)).length <
              50 &&
            scanned < (data.total || scanned)
          ) {
            const next = await api<Queue>(
              `/api/queue?limit=50&offset=${scanned}`,
              options,
            );
            if (version !== ticket.current) return;
            if (!next.items.length) {
              exhausted = true;
              break;
            }
            scanned += next.items.length;
            data.items.push(...next.items);
            data.total = next.total;
          }
        const items = append
          ? [
              ...records.current,
              ...data.items.filter((track) => !existing.has(track.track_id)),
            ]
          : data.items;
        setHasMore(!exhausted && scanned < (data.total ?? scanned));
        setTracks(items);
        setQueue({ ...data, total: data.total ?? items.length });
        setSelected((id) =>
          items.some((track) => track.track_id === id)
            ? id
            : (items[0]?.track_id ?? null),
        );
        setUncertain(new Set());
      } catch (error) {
        if (version === ticket.current) setError((error as Error).message);
      } finally {
        if (version === ticket.current) {
          fetching.current = false;
          setLoading(false);
        }
      }
    },
    [view, filter],
  );
  useEffect(() => {
    void load();
    const generation = ticket.current;
    return () => {
      ticket.current = generation + 1;
    };
  }, [load]);
  const selected =
    tracks.find((track) => track.track_id === selectedId) || null;
  const detail = useQuery({
    queryKey: ["track", selectedId],
    queryFn: () => api<Track>(`/api/tracks/${selectedId}`),
    enabled: selectedId != null,
  });
  const review = useCallback(
    async (track: Track, choice: Verdict | "clear") => {
      const id = track.track_id;
      if (locks.current.has(id) || uncertain.has(id)) return;
      const actual =
        records.current.find((item) => item.track_id === id) || track;
      const previous = actual.verdict;
      const verdict = choice === previous ? "clear" : choice;
      const update = (value: Verdict | null | undefined) =>
        setTracks((items) =>
          items.map((item) =>
            item.track_id === id ? { ...item, verdict: value } : item,
          ),
        );
      locks.current.add(id);
      setPending(new Set(locks.current));
      update(verdict === "clear" ? null : verdict);
      const result = await saveReview(id, verdict);
      locks.current.delete(id);
      setPending(new Set(locks.current));
      if (result.unknown) {
        update(previous);
        setUncertain((ids) => new Set([...ids, id]));
        toast.error(
          "Could not confirm the review. Refresh the browser to check before trying again.",
        );
      } else {
        update(result.verdict);
        queryClient.setQueryData<Track>(["track", id], (detail) =>
          detail ? { ...detail, review: result.verdict } : detail,
        );
        if (!result.saved)
          toast.error("Review was not saved. Please try again.");
      }
    },
    [uncertain],
  );
  const playHistory = (track: Track, items: Track[]) => {
    setTracks(items);
    setSelected(track.track_id);
  };
  return {
    tracks,
    selected,
    detail,
    queue,
    loading,
    hasMore,
    appending,
    error,
    load,
    select: setSelected,
    review,
    pending,
    uncertain,
    filter,
    setFilter,
    playHistory,
  };
}
export type LibraryState = ReturnType<typeof useLibrary>;
export function ReviewActions({
  track,
  library,
}: {
  track: Track;
  library: LibraryState;
}) {
  return (
    <div className="review-actions flex shrink-0 gap-1">
      {(
        [
          ["down", "Dislike", ThumbsDown],
          ["dismiss", "Skip", SkipForward],
          ["up", "Like", Heart],
        ] as const
      ).map(([verdict, label, Icon]) => (
        <Button
          key={verdict}
          variant={track.verdict === verdict ? "secondary" : "ghost"}
          size="icon"
          className={`review-${verdict} size-9 data-[selected=true]:text-primary`}
          data-selected={track.verdict === verdict}
          aria-label={`${label} ${track.title}`}
          aria-pressed={track.verdict === verdict}
          title={label}
          aria-disabled={
            library.pending.has(track.track_id) ||
            library.uncertain.has(track.track_id)
          }
          onClick={(event) => {
            event.stopPropagation();
            void library.review(track, verdict);
          }}
        >
          <Icon className="size-4" />
        </Button>
      ))}
    </div>
  );
}
function useVisibleOutcomes(
  root: React.RefObject<HTMLDivElement | null>,
  tracks: Track[],
  presentation?: string,
) {
  const sent = useRef(new Set<string>()),
    pending = useRef(new Set<string>());
  useEffect(() => {
    if (!presentation || !root.current) return;
    const visible = new Set<number>();
    async function send(id: number) {
      const key = `${presentation}:${id}`;
      if (
        document.visibilityState !== "visible" ||
        sent.current.has(key) ||
        pending.current.has(key)
      )
        return;
      pending.current.add(key);
      try {
        await api(
          "/api/outcomes/display",
          json("POST", { presentation_id: presentation, track_ids: [id] }),
        );
        sent.current.add(key);
      } catch {
        /* A later observation retries; the server also deduplicates. */
      } finally {
        pending.current.delete(key);
      }
    }
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          const id = Number(
            (entry.target as HTMLElement).dataset.outcomeTrackId,
          );
          if (entry.isIntersecting && entry.intersectionRatio >= 0.5) {
            visible.add(id);
            void send(id);
          } else visible.delete(id);
        });
      },
      { threshold: 0.5 },
    );
    root.current
      .querySelectorAll<HTMLElement>(".track-row")
      .forEach((node) => observer.observe(node));
    const resume = () => visible.forEach((id) => void send(id));
    document.addEventListener("visibilitychange", resume);
    return () => {
      observer.disconnect();
      document.removeEventListener("visibilitychange", resume);
    };
  }, [root, tracks, presentation]);
}
export function TrackList({
  library,
  reviewed,
  onOpen,
  onPerson,
}: {
  library: LibraryState;
  reviewed: boolean;
  onOpen: () => void;
  onPerson: (id: number) => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const more = useRef<HTMLDivElement>(null);
  const { hasMore, loading, error, load } = library;
  useEffect(() => {
    const sentinel = more.current;
    if (!sentinel || !hasMore || loading || error) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          observer.disconnect();
          void load(true);
        }
      },
      { root: sentinel.closest("main"), rootMargin: "0px 0px 400px 0px" },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [hasMore, loading, error, load]);
  useVisibleOutcomes(root, library.tracks, library.queue?.presentation_id);
  const notice = queueNotice(library.queue?.assessment);
  const [dismissed, setDismissed] = useState(() => {
    try {
      return sessionStorage.getItem("crate-digger-dismissed-notice") || "";
    } catch {
      return "";
    }
  });
  return (
    <>
      {reviewed && (
        <div className="mb-5 max-w-xs">
          <Choice
            label="Show"
            value={library.filter}
            options={[
              ["", "All reviews"],
              ["up", "Liked"],
              ["dismiss", "Skipped"],
              ["down", "Disliked"],
            ]}
            onChange={library.setFilter}
          />
        </div>
      )}
      <div
        id="notice"
        hidden={!notice || notice === dismissed}
        className="mb-5 rounded-lg border bg-muted p-4"
      >
        <p role="status">{notice}</p>
        <Button
          variant="ghost"
          size="sm"
          aria-label="Dismiss recommendation notice"
          onClick={() => {
            setDismissed(notice);
            try {
              sessionStorage.setItem("crate-digger-dismissed-notice", notice);
            } catch {
              /* Optional storage. */
            }
          }}
        >
          Dismiss
        </Button>
      </div>
      <div id="error" hidden={!library.error || library.appending}>
        {library.error && !library.appending && (
          <Failure error={library.error} retry={() => void library.load()} />
        )}
      </div>
      <div id="tracks" ref={root} aria-label="Tracks">
        {library.loading && !library.tracks.length ? (
          <Loading text="Preparing your tracks…" />
        ) : !library.tracks.length ? (
          <div className="empty-state">
            <h2>
              {reviewed
                ? "No reviews here yet"
                : library.queue?.assessment?.withheld &&
                    !library.queue.assessment.ready
                  ? "Waiting for taste assessments"
                  : "Nothing to recommend yet"}
            </h2>
            <p>
              {library.queue?.assessment?.withheld &&
              !library.queue.assessment.ready
                ? "Your tracks are still here. Complete the assessments to see your recommendations."
                : library.queue?.assessment?.not_recommended
                  ? "None of the assessed tracks are expected to suit your current taste."
                  : "Start a dig to find what DJs are playing."}
            </p>
          </div>
        ) : (
          <>
            <div className="list-heading">
              <span className="column-track">Track</span>
              <span className="column-djs">Played by</span>
              <span className="column-set">Latest set</span>
              <span id="date-heading">
                {reviewed ? "Reviewed" : "Last played"}
              </span>
              <span>Review</span>
            </div>
            {library.tracks.map((track, index) => {
              const people = track.facts?.dj_people || [];
              return (
                <div
                  key={track.track_id}
                  className={`track-row ${library.selected?.track_id === track.track_id ? "selected" : ""}`}
                  data-outcome-track-id={track.track_id}
                >
                  <Button
                    variant="ghost"
                    className="track-select"
                    data-track-id={track.track_id}
                    aria-current={
                      library.selected?.track_id === track.track_id
                        ? "true"
                        : "false"
                    }
                    onClick={() => {
                      library.select(track.track_id);
                      onOpen();
                    }}
                  >
                    <span className="track-number">{index + 1}</span>
                    <Cover track={track} className="row-cover" />
                    <span className="track-title">
                      <strong>{track.title}</strong>
                      <span>{track.artist}</span>
                    </span>
                  </Button>
                  <div
                    className="track-facts"
                    title={(
                      track.facts?.djs || people.map((person) => person.name)
                    ).join(", ")}
                  >
                    {people.slice(0, 5).map((person) => (
                      <a
                        key={person.person_id || person.name}
                        className="dj-profile"
                        href={`?view=people&person=${person.person_id}`}
                        title={person.name}
                        aria-label={`Open ${person.name} profile`}
                        onClick={(event) => {
                          if (event.metaKey || event.ctrlKey) return;
                          event.preventDefault();
                          if (person.person_id) onPerson(person.person_id);
                        }}
                      >
                        <Portrait person={person} />
                      </a>
                    ))}
                    {people.length > 5 && (
                      <span className="portrait-count">
                        +{people.length - 5}
                      </span>
                    )}
                    {!people.length && (track.facts?.djs?.join(", ") || "—")}
                  </div>
                  <span className="latest-set">
                    {track.facts?.latest_set || "—"}
                  </span>
                  <time className="last-seen">
                    {dateLabel(
                      reviewed ? track.reviewed_at : track.facts?.last_seen,
                    )}
                  </time>
                  <ReviewActions track={track} library={library} />
                </div>
              );
            })}
          </>
        )}
      </div>
      {(library.hasMore || (library.appending && library.error)) && (
        <div ref={more} className="mt-5 min-h-8">
          {library.appending && library.error ? (
            <Failure
              error={library.error}
              retry={() => void library.load(true)}
            />
          ) : (
            <p role="status" className="text-sm text-muted-foreground">
              {library.loading ? "Loading more tracks…" : ""}
            </p>
          )}
        </div>
      )}
    </>
  );
}
export function Inspector({ library }: { library: LibraryState }) {
  const track = library.selected;
  if (!track)
    return (
      <p className="p-5 text-sm text-muted-foreground">
        Select a track to see who played it, where and when.
      </p>
    );
  const detail = library.detail.data,
    facts = detail?.facts || {},
    appearances = detail?.appearances || [];
  return (
    <div id="detail">
      <div id="detail-heading" className="space-y-3">
        <Cover track={track} className="hero-cover" />
        <h2>{track.title}</h2>
        <p className="text-muted-foreground">{track.artist}</p>
      </div>
      <div
        id="detail-content"
        className="mt-7 space-y-7"
        aria-busy={library.detail.isPending}
      >
        {library.detail.isPending ? (
          <Loading text="Loading track details…" />
        ) : library.detail.error ? (
          <Failure
            error={library.detail.error}
            retry={() => void library.detail.refetch()}
          />
        ) : (
          <>
            <section className="fact-section">
              <h3>
                {appearances.length &&
                appearances.every((item) => item.kind === "set")
                  ? `Played in ${appearances.length} ${appearances.length === 1 ? "set" : "sets"}`
                  : "Where it’s been played"}
              </h3>
              {!appearances.length && (
                <p className="mt-3 text-sm text-muted-foreground">
                  No set details available yet.
                </p>
              )}
              {appearances.map((item, index) => (
                <article className="appearance mt-5 space-y-2" key={index}>
                  <div className="curator-names flex flex-wrap items-center gap-2">
                    {item.kind === "set" && item.curators?.length ? (
                      item.curators.map((name) => {
                        const person = item.curator_people?.find(
                          (person) => person.name === name,
                        );
                        return (
                          <span
                            key={name}
                            className="inline-flex items-center gap-2"
                          >
                            {person && <Portrait person={person} />}
                            <PreferenceDialog name={name} role="dj" />
                          </span>
                        );
                      })
                    ) : (
                      <strong>{item.curators?.join(", ") || item.title}</strong>
                    )}
                  </div>
                  <ExternalLink
                    href={item.url}
                    className="appearance-event block text-sm"
                  >
                    {item.event || item.title}
                  </ExternalLink>
                  <time className="block text-xs text-muted-foreground">
                    {dateLabel(item.recorded_at)}
                  </time>
                </article>
              ))}
            </section>
            {facts.signals?.some((signal) => signal.value != null) && (
              <section>
                <h3>Around the scene</h3>
                {facts.signals
                  .filter((signal) => signal.value != null)
                  .map((signal) => (
                    <p
                      key={signal.label}
                      className="text-sm text-muted-foreground"
                    >
                      {signal.value} {signal.label}
                    </p>
                  ))}
              </section>
            )}
            {!!facts.co_played_owned?.length && (
              <Accordion type="single" collapsible>
                <AccordionItem value="records">
                  <AccordionTrigger>
                    Alongside your records ({facts.co_played_owned.length})
                  </AccordionTrigger>
                  <AccordionContent>
                    {facts.co_played_owned.map((name) => (
                      <p key={name}>{name}</p>
                    ))}
                  </AccordionContent>
                </AccordionItem>
              </Accordion>
            )}
            {!!facts.credits?.length && (
              <section className="space-y-3">
                <h3>Credits</h3>
                {facts.credits.map((credit) => (
                  <div
                    key={`${credit.name}:${credit.role}`}
                    className="credit-line flex items-center gap-2"
                  >
                    <Portrait person={credit} />
                    <PreferenceDialog
                      name={credit.name}
                      role={credit.role === "artist" ? "producer" : "remixer"}
                    />
                    <span className="text-xs text-muted-foreground">
                      {credit.role}
                    </span>
                  </div>
                ))}
              </section>
            )}
            {!!facts.genres?.length && (
              <section>
                <h3>Set genres</h3>
                <p className="text-sm text-muted-foreground">
                  {facts.genres.join(", ")}
                </p>
              </section>
            )}
            {!!facts.charts?.length && (
              <section>
                <h3>Charts and playlists</h3>
                {facts.charts.map((chart) => (
                  <p key={chart}>{chart}</p>
                ))}
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}

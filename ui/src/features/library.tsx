import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Info, ThumbsUp, SkipForward, ThumbsDown } from "lucide-react";
import { toast } from "sonner";
import { api, json, queryClient } from "@/lib/api";
import { dateLabel, queueNotice } from "@/lib/format";
import type { Person, Queue, Track, Verdict, View } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Hint } from "@/components/ui/tooltip";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Cover, Portrait } from "@/components/artwork";
import { TrackTransition } from "@/components/track-transition";
import { Choice, ExternalLink, Failure } from "@/components/shared";
import { requestArtwork } from "./artwork-loader";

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
type LibraryPage = Queue & { scanned: number; exhausted: boolean };
function libraryQuery(view: View, filter = "") {
  const reviewed = view === "reviewed";
  const queryKey = ["library", view, reviewed ? filter : ""] as const;
  return {
    queryKey,
    queryFn: async (): Promise<LibraryPage> => {
      const data = await readLibraryPage(view, filter, 0);
      return {
        ...data,
        scanned: data.items.length,
        exhausted: !data.items.length,
      };
    },
  };
}
function readLibraryPage(view: View, filter: string, offset: number) {
  return api<Queue>(
    view === "reviewed"
      ? `/api/tracks/reviewed?limit=50&offset=${offset}&${new URLSearchParams(filter ? { verdict: filter } : {})}`
      : `/api/queue?limit=50&offset=${offset}`,
    view === "queue"
      ? { headers: { "X-Presentation-Session": presentationSession } }
      : {},
  );
}
export function useLibrary(view: View) {
  const [selection, setSelection] = useState<Track | null>(null);
  const [history, setHistory] = useState<Track[]>([]);
  const [filter, setFilter] = useState("");
  const [pending, setPending] = useState(new Set<number>());
  const [uncertain, setUncertain] = useState(new Set<number>());
  const [append, setAppend] = useState({
    scope: "",
    loading: false,
    error: "",
  });
  const locks = useRef(new Set<number>());
  const fetching = useRef(new Set<string>());
  const listening = view === "queue" || view === "reviewed";
  const lastView = useRef<View>("queue");
  if (listening) lastView.current = view;
  const listView = lastView.current;
  const scope = `${listView}:${listView === "reviewed" ? filter : ""}`;
  const query = useQuery({
    ...libraryQuery(listView, filter),
    enabled: listening,
  });
  const tracks =
    !listening && history.length ? history : (query.data?.items ?? []);
  useEffect(() => {
    if (view === "queue" && query.data) void requestArtwork(query.data.items);
  }, [view, query.data]);
  const records = useRef(tracks);
  records.current = tracks;
  const selected =
    tracks.find((track) => track.track_id === selection?.track_id) ?? selection;
  const selectedId = selected?.track_id ?? null;
  useEffect(() => {
    // Browsing another list must not replace the song in the player.
    if (!selection && query.data?.items.length)
      setSelection(query.data.items[0]);
  }, [selection, query.data]);
  const select = (id: number | null) => {
    setSelection(tracks.find((track) => track.track_id === id) ?? null);
    if (listening) setHistory([]);
  };
  const detail = useQuery({
    queryKey: ["track", selectedId],
    queryFn: () => api<Track>(`/api/tracks/${selectedId}`),
    enabled: selectedId != null,
  });
  const prefetch = useCallback(
    (target: View) => {
      if (target === "queue" || target === "reviewed")
        void queryClient.prefetchQuery(libraryQuery(target, filter));
    },
    [filter],
  );
  const load = useCallback(
    async (more = false) => {
      if (!listening) return;
      const { queryKey } = libraryQuery(listView, filter);
      if (!more) {
        setUncertain(new Set());
        await queryClient.resetQueries({ queryKey, exact: true });
        return;
      }
      if (fetching.current.has(scope)) return;
      const current = queryClient.getQueryData<LibraryPage>(queryKey);
      if (!current) return;
      fetching.current.add(scope);
      setAppend({ scope, loading: true, error: "" });
      try {
        const offset = listView === "reviewed" ? current.items.length : 0;
        const data = await readLibraryPage(listView, filter, offset);
        const existing = new Set(current.items.map((track) => track.track_id));
        let scanned = offset + data.items.length;
        let exhausted = !data.items.length;
        if (listView === "queue")
          while (
            data.items.filter((track) => !existing.has(track.track_id)).length <
              50 &&
            scanned < (data.total || scanned)
          ) {
            const next = await readLibraryPage(listView, filter, scanned);
            if (!next.items.length) {
              exhausted = true;
              break;
            }
            scanned += next.items.length;
            data.items.push(...next.items);
            data.total = next.total;
          }
        queryClient.setQueryData<LibraryPage>(queryKey, (latest) => ({
          ...data,
          items: [
            ...(latest?.items ?? current.items),
            ...data.items.filter((track) => !existing.has(track.track_id)),
          ],
          scanned,
          exhausted,
        }));
        setAppend({ scope, loading: false, error: "" });
      } catch (error) {
        setAppend({ scope, loading: false, error: (error as Error).message });
      } finally {
        fetching.current.delete(scope);
      }
    },
    [listening, listView, filter, scope],
  );
  const review = useCallback(
    async (track: Track, choice: Verdict | "clear") => {
      const id = track.track_id;
      if (locks.current.has(id) || uncertain.has(id)) return;
      const actual =
        records.current.find((item) => item.track_id === id) || track;
      const previous = actual.verdict;
      const verdict = choice === previous ? "clear" : choice;
      const update = (value: Verdict | null | undefined) => {
        const change = (item: Track) =>
          item.track_id === id ? { ...item, verdict: value } : item;
        queryClient.setQueriesData<LibraryPage>(
          { queryKey: ["library"] },
          (data) => (data ? { ...data, items: data.items.map(change) } : data),
        );
        setSelection((item) => (item ? change(item) : item));
        setHistory((items) => items.map(change));
      };
      locks.current.add(id);
      setPending(new Set(locks.current));
      await queryClient.cancelQueries({ queryKey: ["library"] });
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
      // Refresh membership on the next visit without removing the row being reviewed.
      void queryClient.invalidateQueries({
        queryKey: ["library"],
        refetchType: "none",
      });
    },
    [uncertain],
  );
  const appending =
    append.scope === scope && (append.loading || !!append.error);
  return {
    tracks,
    selected,
    detail,
    queue: query.data ?? null,
    loading: query.isFetching || (append.scope === scope && append.loading),
    listPending: !query.data,
    hasMore:
      !!query.data &&
      !query.data.exhausted &&
      query.data.scanned < (query.data.total ?? query.data.scanned),
    appending,
    error:
      (append.scope === scope && append.error) || query.error?.message || "",
    load,
    prefetch,
    select,
    review,
    pending,
    uncertain,
    filter,
    setFilter,
    playHistory: (track: Track, items: Track[]) => {
      setHistory(items);
      setSelection(track);
    },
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
          ["up", "Like", ThumbsUp],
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
          tooltip={
            track.verdict === verdict ? `Undo ${label.toLowerCase()}` : label
          }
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
      <div
        id="tracks"
        ref={root}
        aria-label="Tracks"
        aria-busy={library.listPending && !library.error}
      >
        {library.listPending ? (
          library.error ? null : (
            <div
              role="status"
              aria-label="Preparing your tracks"
              className="track-skeleton"
            >
              <span className="sr-only">Preparing your tracks…</span>
              {Array.from({ length: 6 }, (_, index) => (
                <div
                  className="flex items-center gap-4 border-b py-3"
                  key={index}
                >
                  <Skeleton className="size-12 shrink-0 rounded-md" />
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-4 w-2/3" />
                    <Skeleton className="h-3 w-1/3" />
                  </div>
                </div>
              ))}
            </div>
          )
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
              <span className="column-set">Latest sets</span>
              <span id="date-heading">
                {reviewed ? "Reviewed" : "Last played"}
              </span>
              <span>Review</span>
            </div>
            {library.tracks.map((track, index) => {
              const people = track.facts?.dj_people || [];
              const latestSets = (
                track.facts?.latest_sets ??
                (track.facts?.latest_set ? [track.facts.latest_set] : [])
              ).slice(0, 3);
              const moreSets =
                latestSets.length === 3
                  ? Math.max(0, (track.facts?.sets || 0) - 3)
                  : 0;
              return (
                <div
                  key={track.track_id}
                  className={`track-row ${library.selected?.track_id === track.track_id ? "selected" : ""}`}
                  data-outcome-track-id={track.track_id}
                  onClick={(event) => {
                    const target = event.target;
                    if (
                      event.defaultPrevented ||
                      !(target instanceof Element) ||
                      !event.currentTarget.contains(target) ||
                      target.closest(
                        "a,button,input,select,textarea,[role=button],[role=link],[role=checkbox],[role=combobox],[role=menuitem],[contenteditable]",
                      )
                    )
                      return;
                    library.select(track.track_id);
                    onOpen();
                  }}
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
                  <div className="track-facts">
                    {people.slice(0, 5).map((person) => (
                      <Hint
                        key={person.person_id || person.name}
                        content={person.name}
                      >
                        <a
                          className="dj-profile"
                          href={`?view=people&person=${person.person_id}`}
                          aria-label={`Open ${person.name} profile`}
                          onClick={(event) => {
                            if (event.metaKey || event.ctrlKey) return;
                            event.preventDefault();
                            if (person.person_id) onPerson(person.person_id);
                          }}
                        >
                          <Portrait person={person} />
                        </a>
                      </Hint>
                    ))}
                    {people.length > 5 && (
                      <Hint
                        content={people
                          .slice(5)
                          .map((person) => person.name)
                          .join(", ")}
                      >
                        <span
                          className="portrait-count"
                          tabIndex={0}
                          aria-label={`${people.length - 5} more DJs`}
                        >
                          +{people.length - 5}
                        </span>
                      </Hint>
                    )}
                    {!people.length && (track.facts?.djs?.join(", ") || "—")}
                  </div>
                  <div className="latest-set">
                    {latestSets.length
                      ? latestSets.map((set, index) => (
                          <span className="latest-set-entry" key={index}>
                            <Hint content={set}>
                              <span className="set-name" tabIndex={0}>
                                {set}
                              </span>
                            </Hint>
                            {index === 2 && moreSets > 0 && (
                              <span
                                className="set-count"
                                aria-label={`${moreSets} more sets`}
                              >
                                +{moreSets}
                              </span>
                            )}
                          </span>
                        ))
                      : "—"}
                  </div>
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
function InspectorSection({
  title,
  help,
  className = "",
  children,
}: {
  title: string;
  help?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <AccordionItem value={title} className={`border-0 ${className}`}>
      <div className="-mx-2 grid grid-cols-[auto_1fr] items-center [&>h3]:col-span-2 [&>h3]:col-start-1 [&>h3]:row-start-1 [&>h3]:grid [&>h3]:grid-cols-subgrid">
        <AccordionTrigger className="col-span-2 grid grid-cols-subgrid items-center gap-0 px-2 py-3 [&>svg]:justify-self-end [&>svg]:translate-y-0">
          <span>{title}</span>
        </AccordionTrigger>
        {help && (
          <Button
            variant="ghost"
            size="icon-xs"
            className="z-10 col-start-2 row-start-1 ml-2 justify-self-start text-muted-foreground"
            aria-label={`About ${title.toLowerCase()}`}
            tooltip={help}
          >
            <Info className="size-4" />
          </Button>
        )}
      </div>
      <AccordionContent>
        <div className="space-y-3">{children}</div>
      </AccordionContent>
    </AccordionItem>
  );
}

export function Inspector({
  library,
  onPerson,
}: {
  library: LibraryState;
  onPerson: (id: number) => void;
}) {
  const incoming = useMemo(
    () => ({
      track: library.selected,
      data: library.detail.data,
      error: library.detail.error,
    }),
    [library.selected, library.detail.data, library.detail.error],
  );
  const [settled, setSettled] = useState(incoming);
  if (!library.detail.isPending && settled !== incoming) setSettled(incoming);
  // Keep the previous title, artwork and facts together until the next response
  // is complete. A loading skeleton between them creates two visible swaps.
  const shown = library.detail.isPending && settled.data ? settled : incoming;
  const track = shown.track;
  if (!track)
    return (
      <p className="p-5 text-sm text-muted-foreground">
        Select a track to see who played it, where and when.
      </p>
    );
  const detail = shown.data,
    facts = detail?.facts || {},
    appearances = (detail?.appearances ?? []).filter(
      (item) => item.kind === "set",
    );
  type CreditPerson = Pick<Person, "person_id" | "name" | "artwork">;
  const credits = new Map<
    number,
    { person: CreditPerson; roles: Set<string> }
  >();
  const addCredit = (person: CreditPerson, role: string) => {
    if (person.person_id == null) return;
    let credit = credits.get(person.person_id);
    if (!credit) {
      credit = { person, roles: new Set() };
      credits.set(person.person_id, credit);
    }
    credit.roles.add(role);
  };
  for (const credit of facts.credits ?? []) addCredit(credit, credit.role);
  for (const appearance of appearances)
    for (const person of appearance.curator_people ?? [])
      addCredit(person, "selector");
  return (
    <div id="detail" aria-busy={library.detail.isPending}>
      <p
        className="detail-loading"
        role="status"
        data-loading={library.detail.isPending}
      >
        {library.detail.isPending
          ? `Loading details for ${library.selected?.title}…`
          : ""}
      </p>
      <TrackTransition trackId={track.track_id}>
        <div className="detail-display" inert={library.detail.isPending}>
          <div id="detail-heading" className="detail-heading space-y-3">
            <Cover track={track} className="hero-cover" />
            <h2>{track.title}</h2>
            <p className="text-muted-foreground">{track.artist}</p>
          </div>
          <div
            id="detail-content"
            className="mt-7 space-y-7"
            aria-busy={library.detail.isPending}
          >
            {shown.error ? (
              <Failure
                error={shown.error}
                retry={() => void library.detail.refetch()}
              />
            ) : detail ? (
              <Accordion
                key={track.track_id}
                type="multiple"
                defaultValue={[
                  "Related sets",
                  "Credits",
                  "Related tracks",
                  "Set genres",
                  "Charts and playlists",
                ]}
                className="detail-ready"
              >
                <InspectorSection title="Related sets" className="fact-section">
                  {!appearances.length && (
                    <p className="mt-3 text-sm text-muted-foreground">
                      No set details available yet.
                    </p>
                  )}
                  {appearances.map((item, index) => (
                    <article className="appearance space-y-2" key={index}>
                      <ExternalLink
                        href={item.url}
                        className="appearance-event block text-sm"
                      >
                        {item.title}
                      </ExternalLink>
                      <time className="block text-xs text-muted-foreground">
                        {dateLabel(item.recorded_at)}
                      </time>
                    </article>
                  ))}
                  {facts.signals?.some((signal) => signal.value != null) && (
                    <div className="pt-2">
                      {facts.signals
                        .filter((signal) => signal.value != null)
                        .map((signal) => (
                          <p
                            key={signal.label}
                            className="text-sm text-muted-foreground"
                          >
                            {signal.label}: {signal.value}
                          </p>
                        ))}
                    </div>
                  )}
                </InspectorSection>
                {!!credits.size && (
                  <InspectorSection title="Credits" className="track-credits">
                    {[...credits].map(([id, { person, roles }]) => (
                      <div key={id} className="credit-line">
                        <a
                          className="credit-person"
                          href={`?view=people&person=${id}`}
                          onClick={(event) => {
                            if (
                              event.metaKey ||
                              event.ctrlKey ||
                              event.shiftKey ||
                              event.altKey
                            )
                              return;
                            event.preventDefault();
                            onPerson(id);
                          }}
                        >
                          <Portrait person={person} />
                          <span>{person.name}</span>
                        </a>
                        <div className="credit-roles">
                          {[...roles].map((role) => (
                            <span key={role} className="credit-role">
                              {role}
                            </span>
                          ))}
                        </div>
                      </div>
                    ))}
                  </InspectorSection>
                )}
                {!!facts.co_played_owned?.length && (
                  <InspectorSection
                    title="Related tracks"
                    className="related-tracks"
                    help="Tracks in your collection that also appear in these sets."
                  >
                    {facts.co_played_owned.map((name) => (
                      <p className="text-sm text-muted-foreground" key={name}>
                        {name}
                      </p>
                    ))}
                  </InspectorSection>
                )}
                {!!facts.genres?.length && (
                  <InspectorSection title="Set genres">
                    <p className="text-sm text-muted-foreground">
                      {facts.genres.join(", ")}
                    </p>
                  </InspectorSection>
                )}
                {!!facts.charts?.length && (
                  <InspectorSection title="Charts and playlists">
                    {facts.charts.map((chart) => (
                      <p key={chart}>{chart}</p>
                    ))}
                  </InspectorSection>
                )}
              </Accordion>
            ) : null}
          </div>
        </div>
      </TrackTransition>
    </div>
  );
}

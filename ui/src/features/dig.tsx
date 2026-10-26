import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import {
  ExternalLink as ExternalLinkIcon,
  ThumbsUp,
  Plus,
  SkipForward,
  ThumbsDown,
  X,
  RotateCw,
  LoaderCircle,
} from "lucide-react";
import { toast } from "sonner";
import { api, ApiError, json, queryClient } from "@/lib/api";
import { saveSelectorReview } from "@/lib/digs";
import { dateLabel, labels } from "@/lib/format";
import type {
  HistoryPerson,
  Page,
  Person,
  PreparedDig,
  Verdict,
  Track,
} from "@/lib/types";
import { useDebounced } from "@/hooks/use-debounced";
import { Cover, Portrait } from "@/components/artwork";
import { Choice, ExternalLink, Failure, Loading } from "@/components/shared";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FeedbackActions } from "@/components/feedback-actions";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { RunBanner, useRuns } from "./runs";
import { requestArtwork } from "./artwork-loader";

export const personKey = (person: Person) =>
  person.name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLocaleLowerCase()
    .replace(/[^\p{L}\p{N}]/gu, "");
export const profileUrl = (person: Person) =>
  person.profile_url ||
  person.artwork?.find((image) => image.profile_url)?.profile_url;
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
  onSearch,
}: {
  add: (person: Person) => void;
  selected: Person[];
  disabled: boolean;
  onSearch: (text: string) => void;
}) {
  const [text, setText] = useState(""),
    [open, setOpen] = useState(false);
  const query = useDebounced(text.trim());
  const found = useQuery({
    queryKey: ["search-people", query],
    queryFn: () =>
      api<Page<Person> & { errors?: { message: string }[] }>(
        `/api/people/search?${new URLSearchParams({ query, limit: "10" })}`,
      ),
    enabled: !!query && open,
  });
  const matches = query === text.trim() ? found.data?.items || [] : [];
  const choose = (person: Person) => {
    add(person);
    setText("");
    onSearch("");
    setOpen(false);
  };
  const manual = !matches.some(
    (person) =>
      person.person_id != null &&
      personKey(person) === personKey({ name: text }),
  );
  return (
    <Command
      label="Add an artist or DJ"
      shouldFilter={false}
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
        className="rounded-xl border-0 bg-card shadow-none dark:bg-card"
        placeholder="Add an artist or DJ…"
        aria-label="Add an artist or DJ"
        aria-expanded={open}
        value={text}
        disabled={disabled}
        onValueChange={(value) => {
          setText(value);
          onSearch(value);
          setOpen(!!value.trim());
        }}
        onFocus={() => setOpen(!!text.trim())}
      />
      <CommandList
        hidden={!open}
        className="dig-matches mt-2 rounded-xl bg-popover shadow-md"
        aria-busy={found.isFetching}
        aria-label="Matching artists"
      >
        <CommandGroup>
          {found.isFetching && (
            <p
              className="dig-search-status px-3 py-2 text-sm text-muted-foreground"
              role="status"
            >
              Searching…
            </p>
          )}
          {matches.map((person, index) => {
            const existing = selected.find(
              (item) => personKey(item) === personKey(person),
            );
            const replacing =
              existing &&
              profileUrl(person) &&
              profileUrl(person) !== profileUrl(existing);
            return (
              <div
                className="flex items-center"
                key={`${person.name}:${profileUrl(person)}:${index}`}
              >
                <CommandItem
                  className="flex-1"
                  disabled={!!existing && !replacing}
                  value={`${index}:${person.name}`}
                  onSelect={() => choose(person)}
                  aria-label={
                    replacing
                      ? `Use this profile for ${person.name}`
                      : `Add ${person.name} to this dig`
                  }
                >
                  <Portrait person={person} />
                  <span>
                    {person.name}
                    {person.provider_label && (
                      <small className="block text-muted-foreground">
                        {person.provider_label}
                      </small>
                    )}
                  </span>
                  {replacing ? (
                    <span className="ml-auto text-xs">Use profile</span>
                  ) : (
                    <Plus className="ml-auto" />
                  )}
                </CommandItem>
                {profileUrl(person) && (
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Open ${person.name} profile`}
                    asChild
                  >
                    <ExternalLink href={profileUrl(person)}>
                      <ExternalLinkIcon className="size-4" />
                    </ExternalLink>
                  </Button>
                )}
              </div>
            );
          })}
          {manual && (
            <CommandItem
              value={`manual:${text}`}
              onSelect={() => choose({ name: text.trim() })}
              disabled={selected.some(
                (person) => personKey(person) === personKey({ name: text }),
              )}
              aria-label={`Add “${text.trim()}” anyway`}
            >
              <Plus />
              Add “{text.trim()}” anyway
            </CommandItem>
          )}
          {found.error && (
            <p className="dig-search-error px-3 py-2 text-sm text-destructive">
              {found.error.message}
            </p>
          )}
          {found.data?.errors?.map((error, i) => (
            <p key={i} className="px-3 py-2 text-sm text-muted-foreground">
              {error.message}
            </p>
          ))}
        </CommandGroup>
      </CommandList>
    </Command>
  );
}
function HistoryEntry({
  person,
  selected,
  add,
  play,
}: {
  person: HistoryPerson;
  selected: boolean;
  add: (person: Person) => void;
  play: (track: Track, tracks: Track[]) => void;
}) {
  const expandable = !!(person.sets?.length || person.recommendations?.length),
    count = person.set_count ?? person.sets?.length;
  const identity = (
    <>
      <Portrait person={person} />
      <span className="dig-history-identity flex-1 text-left">
        <strong className="block">{person.name}</strong>
        <span className="dig-history-facts mt-1 flex flex-wrap gap-x-3 text-sm text-muted-foreground">
          {count != null && (
            <span>
              {count
                ? `${count} ${count === 1 ? "set" : "sets"} checked`
                : "No new sets"}
            </span>
          )}
          {person.recommendations != null && count !== 0 && (
            <span>
              {person.recommendations.length}{" "}
              {person.recommendations.length === 1
                ? "recommendation"
                : "recommendations"}
            </span>
          )}
          {person.sets == null && <span>Older search details unavailable</span>}
        </span>
        <span className="mt-1 block text-xs text-muted-foreground">
          Searched{" "}
          <time title={dateLabel(person.checked_at)}>
            {historyDate(person.checked_at)}
          </time>{" "}
          ·{" "}
          {new Date(person.waiting_until || "") > new Date()
            ? `Back on deck ${historyDate(person.waiting_until)}`
            : "Ready for another search"}
        </span>
      </span>
    </>
  );
  return (
    <AccordionItem value={person.name} asChild>
      <Card className="dig-history-person dig-person-card">
        <div className="dig-history-heading">
          {expandable ? (
            <AccordionTrigger className="min-w-0 flex-1 justify-start gap-3 hover:no-underline">
              {identity}
            </AccordionTrigger>
          ) : (
            <div className="dig-history-static flex min-w-0 items-center gap-3">
              {identity}
            </div>
          )}
          <div className="dig-history-actions">
            {profileUrl(person) && (
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Open ${person.name} profile`}
                asChild
              >
                <ExternalLink href={profileUrl(person)}>
                  <ExternalLinkIcon className="size-4" />
                </ExternalLink>
              </Button>
            )}
            {
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Add ${person.name} to this dig`}
                disabled={selected}
                onClick={() => add(person)}
              >
                {!selected && <Plus className="size-4" />}
                {selected ? "Added" : "Add"}
              </Button>
            }
          </div>
        </div>
        {expandable && (
          <AccordionContent>
            <div className="dig-history-content">
              {!!person.sets?.length && (
                <section className="space-y-2">
                  <h3>Sets checked</h3>
                  {person.sets == null ? (
                    <p>Set titles weren't saved for this older search.</p>
                  ) : !person.sets.length ? (
                    <p>No new sets checked.</p>
                  ) : (
                    person.sets.map((set, index) => (
                      <div className="dig-set" key={index}>
                        <ExternalLink className="dig-set-link" href={set.url}>
                          {set.title}
                          <ExternalLinkIcon aria-hidden="true" />
                        </ExternalLink>
                      </div>
                    ))
                  )}
                </section>
              )}
              {!!person.recommendations?.length && (
                <section className="space-y-2">
                  <h3>Recommended tracks</h3>
                  {person.recommendations == null ? (
                    <p>Recommendations weren't recorded for this search.</p>
                  ) : !person.recommendations.length ? (
                    <p>No recommendations from this search.</p>
                  ) : (
                    person.recommendations.map((track) => {
                      const Icon = track.verdict
                        ? {
                            up: ThumbsUp,
                            down: ThumbsDown,
                            dismiss: SkipForward,
                          }[track.verdict]
                        : null;
                      return (
                        <div
                          key={track.track_id}
                          className="dig-track flex items-center gap-2"
                        >
                          <Button
                            variant="ghost"
                            className="dig-track-play h-auto min-w-0 flex-1 justify-start px-0"
                            aria-label={`Play ${track.title} by ${track.artist}`}
                            onClick={() => play(track, person.recommendations!)}
                          >
                            <Cover track={track} />
                            <span className="min-w-0 text-left">
                              <strong className="block whitespace-normal">
                                {track.title}
                              </strong>
                              <small className="block text-muted-foreground">
                                {track.artist}
                              </small>
                            </span>
                          </Button>
                          {Icon && (
                            <Hint content={labels[track.verdict!]}>
                              <span
                                className="dig-review"
                                tabIndex={0}
                                role="img"
                                aria-label={labels[track.verdict!]}
                              >
                                <Icon className="size-4" />
                              </span>
                            </Hint>
                          )}
                        </div>
                      );
                    })
                  )}
                </section>
              )}
            </div>
          </AccordionContent>
        )}
      </Card>
    </AccordionItem>
  );
}
function RecentSearches({
  source,
  selected,
  add,
  play,
  search,
}: {
  source: string;
  selected: Person[];
  add: (person: Person) => void;
  play: (track: Track, tracks: Track[]) => void;
  search: string;
}) {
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
  if (query.isPending)
    return (
      <div className="dig-history">
        <Loading />
      </div>
    );
  if (query.error)
    return (
      <div className="dig-history">
        <Failure error={query.error} retry={() => void query.refetch()} />
      </div>
    );
  return (
    <div className="dig-history">
      <Accordion type="multiple">
        {query.data.pages
          .flatMap((page) => page.items)
          .map((person) => (
            <HistoryEntry
              key={person.name}
              person={person}
              selected={selected.some(
                (item) => personKey(item) === personKey(person),
              )}
              add={add}
              play={play}
            />
          ))}
      </Accordion>
      {!query.data.pages[0].items.length && (
        <p className="dig-empty">No recent searches found.</p>
      )}
      {query.hasNextPage && (
        <Button
          variant="ghost"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          Show more
        </Button>
      )}
    </div>
  );
}
export function Dig({
  controlsTarget,
  inlineControls,
  openActivity,
  preset,
  play,
  onPresetConsumed,
}: {
  controlsTarget: HTMLElement | null;
  inlineControls: boolean;
  openActivity: () => void;
  preset?: string[];
  play: (track: Track, tracks: Track[]) => void;
  onPresetConsumed: () => void;
}) {
  const [source, setSource] = useState("");
  const [tab, setTab] = useState("next");
  const [text, setText] = useState("");
  const search = useDebounced(text.trim());
  const [pending, setPending] = useState<Set<number>>(new Set());
  const [preparing, setPreparing] = useState(false);
  const [prepareError, setPrepareError] = useState<Error | null>(null);
  const [adding, setAdding] = useState(0);
  const initialised = useRef(new Set<string>());
  const selectorList = useRef<HTMLDivElement>(null);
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
  const { busy, run, start, restore } = useRuns();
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
  const data = query.data;
  const selected =
    data?.selectors.filter(
      (p) => p.included && !p.removed && p.in_batch !== false,
    ) || [];
  const portraits = useQuery<Record<number, Person>>({
    queryKey: ["artwork-people"],
    enabled: false,
    initialData: {},
  });
  const displayed = selected.filter(
    (p) =>
      p.manual ||
      p.sets.length ||
      ["queued", "preparing", "failed", "blocked"].includes(p.status),
  );
  const people = displayed.map((p) =>
    portraits.data[p.person_id]
      ? { ...p, artwork: portraits.data[p.person_id].artwork }
      : p,
  );
  const frozen = foregroundBusy || !!data?.imported || !!data?.locked;

  async function prepare(refresh = false) {
    setPreparing(true);
    setPrepareError(null);
    try {
      await queryClient.cancelQueries({ queryKey: key });
      const next = await api<PreparedDig>(
        "/api/digs/prepare",
        json("POST", { source: data?.source || source || undefined, refresh }),
      );
      queryClient.setQueryData(key, next);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) await restore();
      else setPrepareError(error as Error);
    } finally {
      setPreparing(false);
      void queryClient.invalidateQueries({ queryKey: key });
    }
  }
  useEffect(() => {
    if (
      !data?.source ||
      initialised.current.has(data.source) ||
      data.imported ||
      data.locked ||
      data.busy ||
      foregroundBusy
    )
      return;
    initialised.current.add(data.source);
    // This explicit preparation request may search sources. GET /api/digs remains cache-only.
    void prepare();
    // Initialise once per source; subsequent changes arrive through polling or explicit refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.source, data?.imported, data?.locked, data?.busy, foregroundBusy]);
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
    if (frozen) return;
    setAdding((count) => count + 1);
    try {
      await queryClient.cancelQueries({ queryKey: key });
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
      queryClient.setQueryData(key, next);
    } catch (error) {
      toast.error((error as Error).message);
    } finally {
      setAdding((count) => count - 1);
      void queryClient.invalidateQueries({ queryKey: key });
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

  async function review(personId: number, verdict: Verdict | "clear") {
    if (!data?.source || pending.has(personId)) return;
    setPending((rows) => new Set(rows).add(personId));
    await queryClient.cancelQueries({ queryKey: key });
    const previous = queryClient.getQueryData<PreparedDig>(key);
    queryClient.setQueryData<PreparedDig>(
      key,
      (old) =>
        old && {
          ...old,
          selectors: old.selectors.map((p) =>
            p.person_id === personId
              ? {
                  ...p,
                  verdict: verdict === "clear" ? null : verdict,
                  included: verdict === "up" || verdict === "clear",
                }
              : p,
          ),
        },
    );
    try {
      const next = await saveSelectorReview(data.source, personId, verdict);
      queryClient.setQueryData(key, next);
      void queryClient.invalidateQueries({ queryKey: ["people"] });
      void queryClient.invalidateQueries({ queryKey: ["plan"] });
      void queryClient.invalidateQueries({ queryKey: ["library"] });
      if (verdict === "down" || verdict === "dismiss") {
        toast.success(
          verdict === "down" ? "Selector disliked" : "Selector removed",
          {
            action: {
              label: "Undo",
              onClick: () => void review(personId, "clear"),
            },
          },
        );
      }
    } catch (error) {
      queryClient.setQueryData(key, previous);
      toast.error((error as Error).message);
    } finally {
      setPending((rows) => {
        const next = new Set(rows);
        next.delete(personId);
        return next;
      });
      void queryClient.invalidateQueries({ queryKey: key });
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
  async function remove(personId: number) {
    try {
      await queryClient.cancelQueries({ queryKey: key });
      const next = await api<PreparedDig>(
        `/api/digs/selectors/${personId}?${new URLSearchParams({ source: data!.source })}`,
        { method: "DELETE" },
      );
      queryClient.setQueryData(key, next);
    } catch (error) {
      toast.error((error as Error).message);
    } finally {
      void queryClient.invalidateQueries({ queryKey: key });
    }
  }
  if (query.isPending) return <Loading text="Loading your next dig…" />;
  if (query.error)
    return <Failure error={query.error} retry={() => void query.refetch()} />;
  if (!data?.sources.length)
    return <p>Connect a tracklist source in Settings to start a dig.</p>;
  const controls = (
    <Button
      variant="secondary"
      disabled={
        foregroundBusy ||
        !!data.locked ||
        !!adding ||
        !!pending.size ||
        !data.can_start
      }
      onClick={() => void start("digs-start", { source: data.source })}
    >
      {foregroundBusy || data.locked
        ? run && !["sync", "digs-start"].includes(run.kind)
          ? "Task in progress…"
          : "Digging…"
        : "Start dig"}
    </Button>
  );
  return (
    <div className="dig-editor">
      {data.sources.length > 1 && (
        <Choice
          label="Search source"
          value={data.source}
          options={data.sources.map((s) => [s.name, s.label])}
          onChange={setSource}
        />
      )}
      <SearchPeople
        selected={selected}
        add={(person) => void add(person)}
        disabled={frozen}
        onSearch={setText}
      />
      <Tabs value={tab} onValueChange={setTab} className="dig-tabs">
        <div className="dig-tab-heading">
          <TabsList variant="line" aria-label="Dig views">
            <TabsTrigger value="next">On deck</TabsTrigger>
            <TabsTrigger value="history">History</TabsTrigger>
          </TabsList>
          <Button
            variant="ghost"
            size="icon"
            aria-label="Refresh sets"
            disabled={frozen || preparing || data.pending}
            onClick={() => void prepare(true)}
          >
            <RotateCw />
          </Button>
        </div>
        <TabsContent value="next">
          {prepareError && (
            <Failure error={prepareError} retry={() => void prepare()} />
          )}
          <div
            ref={selectorList}
            className="dig-selectors dig-grid"
            aria-label="Artists in this dig"
          >
            {people.map((person) => (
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
                {["queued", "preparing"].includes(person.status) && (
                  <span className="dig-set-spinner" aria-hidden="true">
                    <LoaderCircle className="size-5 motion-safe:animate-spin" />
                  </span>
                )}
                <div className="dig-selector-heading">
                  <strong>
                    <a
                      className="dig-person-name"
                      href={`?view=people&person=${person.person_id}`}
                    >
                      {person.name}
                    </a>
                  </strong>
                  <FeedbackActions
                    showLike={false}
                    dismissLabel="Remove"
                    name={person.name}
                    verdict={person.verdict}
                    disabled={frozen}
                    pending={pending.has(person.person_id)}
                    onReview={(verdict) => {
                      const next =
                        person.verdict === verdict ? "clear" : verdict;
                      const action = () => review(person.person_id, next);
                      if (next === "down" || next === "dismiss")
                        void leave(person.person_id, action);
                      else void action();
                    }}
                  />
                </div>
                <div className="dig-selector-sets">
                  {person.sets.map((set) => (
                    <div className="dig-prepared-set" key={set.url}>
                      <ExternalLink className="dig-set-link" href={set.url}>
                        {set.title}
                        <ExternalLinkIcon aria-hidden="true" />
                      </ExternalLink>
                    </div>
                  ))}
                  {["failed", "blocked"].includes(person.status) && (
                    <div className="dig-selector-error">
                      <p role="status">Couldn’t check sets. {person.error}</p>
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={frozen}
                        onClick={() => void add(person, true)}
                      >
                        Retry
                      </Button>
                    </div>
                  )}
                  {!person.sets.length && person.status === "empty" && (
                    <div className="dig-selector-empty">
                      <p>No new sets</p>
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label={`Remove ${person.name} from this dig`}
                        disabled={frozen}
                        onClick={() =>
                          void leave(person.person_id, () =>
                            remove(person.person_id),
                          )
                        }
                      >
                        <X /> Remove
                      </Button>
                    </div>
                  )}
                </div>
              </Card>
            ))}
          </div>
          {!people.length && !data.pending && !preparing && !prepareError && (
            <p className="dig-empty">
              No new sets ready. Add a selector or choose someone from History.
            </p>
          )}
        </TabsContent>
        <TabsContent value="history">
          <RecentSearches
            source={data.source}
            search={search}
            selected={selected}
            add={(person) => void add(person)}
            play={play}
          />
        </TabsContent>
      </Tabs>
      {inlineControls ? (
        <footer className="dig-footer">
          {controls}
          <RunBanner persistent digOnly openActivity={openActivity} />
        </footer>
      ) : (
        controlsTarget && createPortal(controls, controlsTarget)
      )}
    </div>
  );
}

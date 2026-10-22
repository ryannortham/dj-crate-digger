import { useEffect, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import {
  ExternalLink as ExternalLinkIcon,
  ThumbsUp,
  Plus,
  Search,
  SkipForward,
  ThumbsDown,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { dateLabel, labels } from "@/lib/format";
import type {
  HistoryPerson,
  Page,
  Person,
  Plan,
  SourcePlan,
  Track,
} from "@/lib/types";
import { useDebounced } from "@/hooks/use-debounced";
import { Cover, Portrait } from "@/components/artwork";
import { Choice, ExternalLink, Failure, Loading } from "@/components/shared";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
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
import { useRuns } from "./runs";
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
const drafts = new Map<string, Person[]>();
function SearchPeople({
  add,
  selected,
  disabled,
}: {
  add: (person: Person) => void;
  selected: Person[];
  disabled: boolean;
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
      className="dig-add overflow-visible rounded-lg border bg-card"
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
        asChild
        placeholder="Add an artist or DJ…"
        aria-label="Add an artist or DJ"
        value={text}
        disabled={disabled}
        onValueChange={(value) => {
          setText(value);
          setOpen(!!value.trim());
        }}
        onFocus={() => setOpen(!!text.trim())}
      >
        <input aria-expanded={open} />
      </CommandInput>
      <CommandList
        hidden={!open}
        className="dig-matches"
        aria-busy={found.isFetching}
        aria-label="Matching people"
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
          Last searched {dateLabel(person.checked_at)} ·{" "}
          {new Date(person.waiting_until || "") > new Date()
            ? `Back on deck ${dateLabel(person.waiting_until)}`
            : "Ready for another search"}
        </span>
      </span>
    </>
  );
  return (
    <AccordionItem value={person.name} className="dig-history-person">
      <div className="flex items-center gap-3">
        {expandable ? (
          <AccordionTrigger className="min-w-0 flex-1 justify-start gap-3 hover:no-underline">
            {identity}
          </AccordionTrigger>
        ) : (
          <div className="flex min-w-0 flex-1 items-center gap-3 py-5">
            {identity}
          </div>
        )}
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
        {!selected && (
          <Button
            variant="ghost"
            size="sm"
            aria-label={`Add ${person.name} to this dig`}
            onClick={() => add(person)}
          >
            <Plus className="size-4" />
            Add
          </Button>
        )}
      </div>
      {expandable && (
        <AccordionContent>
          <div className="dig-history-content grid gap-6 pb-4 md:grid-cols-2">
            <section className="space-y-3">
              <h3>Sets checked</h3>
              {person.sets == null ? (
                <p>Set titles weren't saved for this older search.</p>
              ) : !person.sets.length ? (
                <p>No new sets checked.</p>
              ) : (
                person.sets.map((set, index) => (
                  <div className="dig-set" key={index}>
                    <ExternalLink href={set.url}>{set.title}</ExternalLink>
                    <p className="text-xs text-muted-foreground">
                      {dateLabel(set.recorded_at)}
                    </p>
                  </div>
                ))
              )}
            </section>
            <section className="space-y-3">
              <h3>Recommended tracks</h3>
              {person.recommendations == null ? (
                <p>Recommendations weren't recorded for this search.</p>
              ) : !person.recommendations.length ? (
                <p>No recommendations from this search.</p>
              ) : (
                person.recommendations.map((track) => {
                  const Icon = track.verdict
                    ? { up: ThumbsUp, down: ThumbsDown, dismiss: SkipForward }[
                        track.verdict
                      ]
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
          </div>
        </AccordionContent>
      )}
    </AccordionItem>
  );
}
function RecentSearches({
  source,
  selected,
  add,
  play,
}: {
  source: string;
  selected: Person[];
  add: (person: Person) => void;
  play: (track: Track, tracks: Track[]) => void;
}) {
  const [open, setOpen] = useState(false),
    [text, setText] = useState("");
  const search = useDebounced(text.trim());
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
    enabled: open,
  });
  return (
    <Accordion
      type="single"
      collapsible
      onValueChange={(value) => setOpen(!!value)}
      className="dig-history mt-10"
    >
      <AccordionItem value="history">
        <AccordionTrigger>Recently searched</AccordionTrigger>
        <AccordionContent>
          <Input
            className="my-4 max-w-sm"
            aria-label="Filter recently searched people"
            type="search"
            placeholder="Find a person"
            value={text}
            onChange={(event) => {
              setText(event.target.value);
            }}
          />
          {query.isPending ? (
            <Loading />
          ) : query.error ? (
            <Failure error={query.error} retry={() => void query.refetch()} />
          ) : (
            <>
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
                <p>No recent searches found.</p>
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
            </>
          )}
        </AccordionContent>
      </AccordionItem>
    </Accordion>
  );
}
function DigSource({
  source,
  plan,
  preset,
  play,
}: {
  source: string;
  plan: SourcePlan;
  preset?: string[];
  play: (track: Track, tracks: Track[]) => void;
}) {
  const [selected, setSelected] = useState<Person[]>(() =>
    preset
      ? preset.map((name) => ({ name }))
      : (drafts.get(source) ?? plan.plan.slice(0, plan.stop_after ?? 10)),
  );
  const portraits = useQuery<Record<number, Person>>({
    queryKey: ["artwork-people"],
    enabled: false,
    initialData: {},
  });
  const displayed = selected.map((person) => {
    const saved =
      person.person_id === undefined
        ? undefined
        : portraits.data[person.person_id];
    return saved ? { ...person, artwork: saved.artwork } : person;
  });
  useEffect(() => {
    void requestArtwork([], selected);
  }, [selected]);
  const { busy, start } = useRuns();
  useEffect(() => {
    drafts.set(source, selected);
  }, [source, selected]);
  const add = (person: Person) =>
    setSelected((rows) => {
      const index = rows.findIndex(
        (item) => personKey(item) === personKey(person),
      );
      return index < 0
        ? [...rows, person]
        : rows.map((item, i) => (i === index ? person : item));
    });
  return (
    <div className="dig-editor">
      <div className="mb-7 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2>Next on deck</h2>
          <p
            role="status"
            className="dig-count mt-1 text-sm text-muted-foreground"
          >
            {selected.length} {selected.length === 1 ? "person" : "people"}{" "}
            selected
          </p>
        </div>
        <Button
          disabled={busy || !selected.length || !!plan.blocked_until}
          onClick={async () => {
            const run = await start("sync", {
              artists: selected.map((person) => person.name),
              source,
            });
            if (run?.status === "done") drafts.clear();
          }}
        >
          <Search className="size-4" />
          {busy ? "Digging…" : "Start dig"}
        </Button>
      </div>
      {plan.blocked_until && (
        <p className="mb-5 text-sm text-muted-foreground">
          Searching is paused until{" "}
          {new Date(plan.blocked_until).toLocaleString("en-GB")}. You can still
          prepare your selection.
        </p>
      )}
      <SearchPeople selected={displayed} add={add} disabled={busy} />
      <div className="dig-grid mt-6" aria-label="People in this dig">
        {displayed.map((person) => (
          <article className="dig-person group" key={personKey(person)}>
            <Portrait person={person} className="dig-portrait" />
            <Button
              variant="secondary"
              size="icon-sm"
              className="dig-remove absolute right-2 top-2 shadow-sm"
              aria-label={`Remove ${person.name} from this dig`}
              disabled={busy}
              onClick={() =>
                setSelected((rows) =>
                  rows.filter((item) => personKey(item) !== personKey(person)),
                )
              }
            >
              <X className="size-3.5" />
            </Button>
            <ExternalLink
              href={profileUrl(person)}
              className="dig-person-name mt-3 block text-sm font-medium"
            >
              {person.name}
            </ExternalLink>
          </article>
        ))}
      </div>
      {!selected.length && (
        <p className="py-6 text-muted-foreground">
          No people are due yet. Add someone above or choose from your recent
          searches.
        </p>
      )}
      <RecentSearches
        source={source}
        selected={selected}
        add={add}
        play={play}
      />
    </div>
  );
}
export function Dig({
  preset,
  play,
}: {
  preset?: string[];
  play: (track: Track, tracks: Track[]) => void;
}) {
  const [selected, setSelected] = useState("");
  const plan = useQuery({
    queryKey: ["plan"],
    queryFn: () => api<Plan>("/api/tracklists/fetch?dry_run=true"),
    staleTime: 0,
  });
  if (plan.isPending) return <Loading text="Preparing your next search…" />;
  if (plan.error)
    return <Failure error={plan.error} retry={() => void plan.refetch()} />;
  const sources = Object.entries(plan.data.sources || {}).filter(
    ([, source]) => source.can_search_people !== false,
  );
  if (!sources.length)
    return <p>Connect a tracklist source in Settings to start a dig.</p>;
  const source = selected || sources[0][0];
  return (
    <>
      {sources.length > 1 && (
        <div className="mb-5 max-w-xs">
          <Choice
            label="Search source"
            value={source}
            options={sources.map(([key, value]) => [key, value.label || key])}
            onChange={setSelected}
          />
        </div>
      )}
      <DigSource
        key={source}
        source={source}
        plan={plan.data.sources[source]}
        preset={preset}
        play={play}
      />
    </>
  );
}

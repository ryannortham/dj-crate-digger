import { useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { personKey, profileUrl } from "@/lib/digs";
import type { Page, Person } from "@/lib/types";
import { useDebounced } from "@/hooks/use-debounced";
import { Portrait } from "@/components/artwork";
import { Failure } from "@/components/shared";
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";

// Some phone keyboards shrink only the visual viewport. Let the final match
// scroll above the keyboard even when the layout viewport stays the same size.
function useVisibleMatches(showing: boolean) {
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = list.current;
    const viewport = window.visualViewport;
    if (!showing || !element || !viewport) return;
    const update = () => {
      const bottom = viewport.offsetTop + viewport.height;
      element.style.setProperty(
        "--visible-match-height",
        `${Math.max(0, bottom - element.getBoundingClientRect().top)}px`,
      );
    };
    update();
    viewport.addEventListener("resize", update);
    viewport.addEventListener("scroll", update);
    return () => {
      element.style.removeProperty("--visible-match-height");
      viewport.removeEventListener("resize", update);
      viewport.removeEventListener("scroll", update);
    };
  }, [showing]);
  return list;
}

function matchingArtists(
  stored: Person[],
  catalogue: Person[],
  exclude: string[],
) {
  const local = stored.filter((person) => person.person_id != null);
  const database = local.length
    ? local
    : catalogue.filter((person) => person.person_id != null);
  const names = new Set(database.map(personKey));
  const excluded = new Set(exclude.map((name) => personKey({ name })));
  return [
    ...database,
    ...catalogue
      .filter(
        (person) => person.person_id == null && !names.has(personKey(person)),
      )
      .slice(0, 3),
  ].filter((person) => !excluded.has(personKey(person)));
}

export function useArtistMatches(
  search: string,
  open: boolean,
  exclude: string[] = [],
) {
  const query = useDebounced(search);
  const stored = useQuery({
    queryKey: ["search-people", search, "stored"],
    queryFn: () =>
      api<Page<Person>>(
        `/api/people/search?${new URLSearchParams({ query: search, limit: "10", catalogue: "false" })}`,
      ),
    enabled: !!search && open,
  });
  const found = useQuery({
    queryKey: ["search-people", query],
    queryFn: () =>
      api<Page<Person> & { errors?: { message: string }[] }>(
        `/api/people/search?${new URLSearchParams({ query, limit: "10" })}`,
      ),
    enabled: !!query && query === search && open,
  });
  const catalogue = query === search ? found.data?.items || [] : [];
  const matches = matchingArtists(stored.data?.items || [], catalogue, exclude);
  const fetching = stored.isFetching || query !== search || found.isFetching;
  const error = stored.error || (query === search ? found.error : null);
  return { matches, fetching, error };
}

export function ArtistSearch({
  add,
  selected,
  disabled,
  text,
  onTextChange,
  id,
  inputVariant = "search",
  label = "Add an artist or DJ",
  placeholder = "Add an artist...",
  optionLabel = (person) => person.name,
  exclude = [],
  inputWrapper = (input) => input,
}: {
  add: (person: Person, refresh?: boolean) => boolean | Promise<boolean>;
  selected: Person[];
  disabled: boolean;
  text: string;
  onTextChange: (value: string) => void;
  id?: string;
  inputVariant?: "search" | "plain";
  label?: string;
  placeholder?: string;
  optionLabel?: (person: Person) => string;
  exclude?: string[];
  inputWrapper?: (input: ReactNode, clear: () => void) => ReactNode;
}) {
  const field = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState("");
  const [submitting, setSubmitting] = useState(false);
  function clear() {
    field.current?.focus();
    onTextChange("");
    setOpen(false);
  }
  const search = text.trim();
  const showing = open && !!search;
  const list = useVisibleMatches(showing);
  const { matches, fetching, error } = useArtistMatches(search, open, exclude);
  const firstMatch = matches.length ? `0:${matches[0].name}` : "";
  useEffect(() => {
    setActive(firstMatch || `manual:${search}`);
  }, [search, firstMatch]);
  const included = (person: Person) =>
    selected.some((item) => personKey(item) === personKey(person));
  const choose = async (person: Person) => {
    if (submitting || disabled) return;
    setSubmitting(true);
    try {
      const saved = await add(person, included(person));
      if (saved) {
        onTextChange("");
        setOpen(false);
      }
    } finally {
      setSubmitting(false);
    }
  };
  const manual = !matches.some(
    (person) =>
      person.person_id != null &&
      personKey(person) === personKey({ name: text }),
  );
  const renderSearchMatches = () => (
    <CommandList
      ref={list}
      hidden={!showing}
      className="dig-matches mt-2 rounded-md bg-popover shadow-md"
      aria-busy={fetching || submitting}
      aria-label="Matching artists"
    >
      <CommandGroup>
        {matches.map((person, index) => (
          <CommandItem
            key={`${person.name}:${profileUrl(person)}:${index}`}
            disabled={disabled || submitting}
            value={`${index}:${person.name}`}
            onSelect={() => void choose(person)}
            aria-label={optionLabel(person)}
          >
            <Portrait person={person} />
            <span className="min-w-0">
              <span className="block truncate">{person.name}</span>
              {person.provider_label && (
                <small className="block text-muted-foreground">
                  {person.provider_label}
                  {matches.some(
                    (other) =>
                      other !== person &&
                      other.name === person.name &&
                      other.provider === person.provider,
                  ) && person.external_id
                    ? " · ID " + person.external_id
                    : ""}
                </small>
              )}
            </span>
            {inputVariant === "plain" && included(person) && (
              <small className="ml-auto text-muted-foreground">On Deck</small>
            )}
          </CommandItem>
        ))}
        {manual && (
          <CommandItem
            value={`manual:${text}`}
            onSelect={() => void choose({ name: text.trim() })}
            disabled={disabled || submitting}
            aria-label={`Add “${text.trim()}”`}
          >
            Add “{text.trim()}”
          </CommandItem>
        )}
        {(fetching || submitting) && (
          <p
            className="dig-search-status px-3 py-2 text-sm text-muted-foreground"
            role="status"
          >
            {submitting ? "Adding artist…" : "Searching…"}
          </p>
        )}
        {error && <Failure error={error} />}
      </CommandGroup>
    </CommandList>
  );
  return (
    <Command
      label={label}
      shouldFilter={false}
      value={active}
      onValueChange={setActive}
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
      {inputWrapper(
        <CommandInput
          ref={field}
          id={id}
          variant={inputVariant}
          className={
            inputVariant === "search"
              ? "rounded-lg border-transparent bg-card shadow-none hover:bg-accent dark:bg-card dark:hover:bg-accent"
              : undefined
          }
          placeholder={placeholder}
          aria-label={label}
          aria-expanded={showing}
          value={text}
          maxLength={200}
          onKeyDown={(event) => {
            if (event.key === "Enter" && event.nativeEvent.isComposing) {
              event.preventDefault();
              event.stopPropagation();
            }
          }}
          disabled={disabled}
          readOnly={submitting}
          onValueChange={(value) => {
            onTextChange(value);
            setOpen(!!value.trim());
          }}
          onFocus={() => setOpen(!!text.trim())}
        />,
        clear,
      )}
      {renderSearchMatches()}
    </Command>
  );
}

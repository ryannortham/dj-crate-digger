import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useMobile } from "@/hooks/use-mobile";
import { Pickaxe, Check, Plus } from "lucide-react";
import { api, json, queryClient, readStorage, writeStorage } from "@/lib/api";
import { isForegroundRun } from "@/lib/runs";
import {
  cacheDig,
  isOnDeck,
  personKey,
  profileUrl,
  removeSelector,
} from "@/lib/digs";
import type { Person, PreparedDig } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Failure } from "@/components/shared";
import { useRuns } from "./runs";

export function useDigSource(): [string, (source: string) => void] {
  const source = useQuery({
    queryKey: ["dig-source"],
    queryFn: () => readStorage("dig-source"),
    initialData: () => readStorage("dig-source"),
    enabled: false,
    staleTime: Infinity,
  });
  return [
    source.data,
    (next) => {
      writeStorage("dig-source", next);
      queryClient.setQueryData(["dig-source"], next);
    },
  ];
}

export function useDigSelection(requestedSource?: string, enabled = true) {
  const [selectedSource] = useDigSource();
  const source = requestedSource ?? selectedSource;
  const { busy, run } = useRuns();
  const [pendingDig, setPendingDig] = useState<Set<string>>(new Set());
  const [digError, setDigError] = useState("");
  const dig = useQuery({
    queryKey: ["dig", source],
    queryFn: () =>
      api<PreparedDig>(
        `/api/digs?${new URLSearchParams(source ? { source } : {})}`,
      ),
    enabled,
    staleTime: 0,
    refetchInterval: (query) =>
      pendingDig.size
        ? false
        : query.state.data?.pending || query.state.data?.busy
          ? 1000
          : false,
  });
  const deck = dig.data;
  const digLocked =
    !deck?.sources.length ||
    !!deck.imported ||
    !!deck.locked ||
    (busy && (!run || isForegroundRun(run.kind)));
  const onDeck = (person: Person, data = deck) =>
    data?.selectors.find(
      (row) =>
        isOnDeck(row) &&
        (row.person_id === person.person_id ||
          personKey(row) === personKey(person)),
    );
  async function toggleDig(person: Person) {
    const key = personKey(person);
    if (!deck || digLocked || pendingDig.has(key)) return;
    setPendingDig((old) => new Set(old).add(key));
    setDigError("");
    const selected = onDeck(person);
    try {
      await queryClient.cancelQueries({ queryKey: ["dig"] });
      let next: PreparedDig;
      if (selected)
        next = await removeSelector(deck.source, selected.person_id);
      else {
        try {
          next = await api<PreparedDig>(
            "/api/digs/selectors",
            json("POST", {
              name: person.name,
              source: deck.source,
              profile_url: profileUrl(person),
              artwork: person.artwork,
            }),
          );
        } catch (error) {
          next = await api<PreparedDig>(
            `/api/digs?${new URLSearchParams({ source: deck.source })}`,
          );
          if (!onDeck(person, next)) throw error;
        }
        if (!onDeck(person, next)) throw new Error("Artist was not added.");
      }
      cacheDig(next);
    } catch {
      setDigError(
        `Couldn’t ${selected ? "remove" : "add"} ${person.name} ${selected ? "from" : "to"} On Deck. Please try again.`,
      );
    } finally {
      setPendingDig((old) => {
        const next = new Set(old);
        next.delete(key);
        return next;
      });
      void queryClient.invalidateQueries({ queryKey: ["dig"] });
    }
  }
  return { dig, digLocked, pendingDig, digError, onDeck, toggleDig };
}

export function DigSelectionError({
  selection,
}: {
  selection: ReturnType<typeof useDigSelection>;
}) {
  return (
    <>
      {selection.dig.error && (
        <Failure
          error={selection.dig.error}
          retry={() => void selection.dig.refetch()}
        />
      )}
      {selection.digError && <Failure error={selection.digError} />}
    </>
  );
}

export function DigToggle({
  person,
  selection,
  className,
  disabled = false,
  iconOnly = false,
}: {
  person: Person;
  selection: ReturnType<typeof useDigSelection>;
  className?: string;
  disabled?: boolean;
  iconOnly?: boolean;
}) {
  const compact = useMobile();
  const { dig, digLocked, pendingDig, onDeck, toggleDig } = selection;
  return (
    <Button
      variant="ghost"
      size="icon"
      className={`dig-membership-toggle ${className ?? ""}`}
      aria-label={`${onDeck(person) ? "Remove" : "Add"} ${person.name} ${onDeck(person) ? "from" : "to"} next dig`}
      aria-pressed={!!onDeck(person)}
      aria-busy={pendingDig.has(personKey(person))}
      disabled={
        disabled ||
        dig.isPending ||
        dig.isError ||
        digLocked ||
        pendingDig.has(personKey(person))
      }
      tooltip={onDeck(person) ? "Remove from next dig" : "Add to next dig"}
      onClick={() => void toggleDig(person)}
    >
      {compact && !iconOnly ? (
        onDeck(person) ? (
          <>
            <Check />
            In next dig
          </>
        ) : (
          <>
            <Plus />
            Add to dig
          </>
        )
      ) : (
        <Pickaxe className="size-4" />
      )}
    </Button>
  );
}

import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useId, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { api, json, queryClient, readStorage, writeStorage } from "@/lib/api";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Button } from "@/components/ui/button";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { Label } from "@/components/ui/label";
import { Failure, Loading } from "@/components/shared";

interface NameRule {
  name: string;
  variants: string[];
}
interface Names {
  items: NameRule[];
  people: { name: string }[];
}
interface Draft {
  name: string;
  variant: string;
}
const storageKey = "artist-names-draft";
const compositeKey = "artist-composite-draft";
const groupsKey = "artist-name-groups-draft";
const mainKey = "artist-main-name-draft";
const compareNames = new Intl.Collator("en", {
  sensitivity: "base",
  numeric: true,
}).compare;
const sameName = (a: string, b: string) =>
  a.toLocaleLowerCase() === b.toLocaleLowerCase();

function readDraft(key: string): Draft {
  try {
    const draft: unknown = JSON.parse(readStorage(key));
    if (
      !draft ||
      typeof draft !== "object" ||
      ("original" in draft && draft.original)
    ) {
      return { name: "", variant: "" };
    }
    return {
      name: "name" in draft && typeof draft.name === "string" ? draft.name : "",
      variant:
        "variant" in draft && typeof draft.variant === "string"
          ? draft.variant
          : "",
    };
  } catch {
    return { name: "", variant: "" };
  }
}

function readGroups(): string[] {
  try {
    const saved: unknown = JSON.parse(readStorage(groupsKey));
    if (Array.isArray(saved))
      return saved.filter(
        (name): name is string => typeof name === "string" && !!name.trim(),
      );
  } catch {
    /* Older drafts contain one main name and variant. */
  }
  const previous = readDraft(storageKey);
  return previous.name.trim() ? [previous.name.trim()] : [];
}

function AddButton({ label, disabled }: { label: string; disabled: boolean }) {
  return (
    <InputGroupAddon align="inline-end" className="name-add-action">
      <InputGroupButton
        type="submit"
        size="icon-sm"
        aria-label={label}
        title={label}
        disabled={disabled}
      >
        <Plus />
      </InputGroupButton>
    </InputGroupAddon>
  );
}

function NameRow({
  name,
  busy,
  remove,
  label = `Remove ${name}`,
  description = "This name will no longer be kept together as a single artist. Your tracks will remain in your library.",
  error,
  children,
}: {
  name: string;
  busy: boolean;
  remove: () => Promise<boolean>;
  label?: string;
  description?: string;
  error?: Error;
  children?: ReactNode;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <div className="name-row">
      {children || <span className="min-w-0 break-words">{name}</span>}
      <AlertDialog
        open={confirming}
        onOpenChange={(value) => {
          if (!busy) setConfirming(value);
        }}
      >
        <AlertDialogTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            disabled={busy}
            aria-label={label}
            title={label}
          >
            <X />
          </Button>
        </AlertDialogTrigger>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{label}?</AlertDialogTitle>
            <AlertDialogDescription>{description}</AlertDialogDescription>
          </AlertDialogHeader>
          {error && <Failure error={error} />}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={busy}
              onClick={(event) => {
                event.preventDefault();
                void remove().then((removed) => {
                  if (removed) setConfirming(false);
                });
              }}
            >
              {busy ? "Removing…" : "Remove"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function NameSearch({
  label,
  action,
  value,
  edit,
  people,
  busy,
  add,
}: {
  label: string;
  action: string;
  value: string;
  edit: (value: string) => void;
  people: Names["people"];
  busy: boolean;
  add: (value: string) => Promise<boolean>;
}) {
  const id = useId();
  const [suggesting, setSuggesting] = useState(false);
  const [selected, setSelected] = useState("");
  const pending = useRef(false);
  const matches = people
    .filter((person) =>
      person.name
        .toLocaleLowerCase()
        .includes(value.trim().toLocaleLowerCase()),
    )
    .sort((a, b) => compareNames(a.name, b.name))
    .slice(0, 12);
  async function submit(name: string) {
    if (busy || pending.current || !name.trim()) return;
    pending.current = true;
    try {
      if (await add(name.trim())) {
        edit("");
        setSuggesting(false);
      }
    } finally {
      pending.current = false;
    }
  }
  const hasSuggestions = suggesting && !!value.trim();
  return (
    <form
      className="name-form"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(
          hasSuggestions &&
            !sameName(selected, value.trim()) &&
            matches.some((person) => person.name === selected)
            ? selected
            : value,
        );
      }}
    >
      <Label asChild>
        <span id={`${id}-label`}>{label}</span>
      </Label>
      <Command
        label={label}
        shouldFilter={false}
        value={selected}
        onValueChange={setSelected}
        className="name-search"
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget))
            setSuggesting(false);
        }}
      >
        <CommandInput
          aria-labelledby={`${id}-label`}
          variant="search"
          value={value}
          maxLength={200}
          placeholder="Search artist names…"
          readOnly={busy}
          onFocus={() => setSuggesting(!!value.trim())}
          addon={<AddButton label={action} disabled={busy || !value.trim()} />}
          aria-expanded={hasSuggestions}
          onValueChange={(next) => {
            edit(next);
            setSuggesting(true);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") setSuggesting(false);
            if (event.key === "Enter") {
              if (event.nativeEvent.isComposing) {
                event.preventDefault();
                event.stopPropagation();
                return;
              }
              event.preventDefault();
              event.stopPropagation();
              event.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <CommandList hidden={!hasSuggestions} aria-label="Matching names">
          <CommandEmpty>
            No matching names. Press Enter to add this name.
          </CommandEmpty>
          <CommandGroup>
            {!matches.some((person) => sameName(person.name, value.trim())) && (
              <CommandItem
                value={value.trim()}
                disabled={busy}
                onSelect={() => void submit(value)}
              >
                Add “{value.trim()}”
              </CommandItem>
            )}
            {matches.map((person) => (
              <CommandItem
                key={person.name}
                value={person.name}
                disabled={busy}
                onSelect={() => void submit(person.name)}
              >
                {person.name}
              </CommandItem>
            ))}
          </CommandGroup>
        </CommandList>
      </Command>
    </form>
  );
}

function VariantForm({
  rule,
  people,
  busy,
  add,
}: {
  rule: NameRule;
  people: Names["people"];
  busy: boolean;
  add: (name: string, variant: string) => Promise<boolean>;
}) {
  const key = `${storageKey}/${rule.name}`;
  const [variant, setVariant] = useState(() =>
    readStorage(key)
      ? readDraft(key).variant
      : sameName(readDraft(storageKey).name, rule.name)
        ? readDraft(storageKey).variant
        : "",
  );
  return (
    <NameSearch
      label="Add a variant"
      action={`Add variant to ${rule.name}`}
      value={variant}
      busy={busy}
      edit={(value) => {
        setVariant(value);
        writeStorage(key, JSON.stringify({ name: rule.name, variant: value }));
      }}
      people={people.filter(
        (person) =>
          !sameName(person.name, rule.name) &&
          !rule.variants.some((variant) => sameName(variant, person.name)),
      )}
      add={(value) =>
        sameName(value, rule.name) ||
        rule.variants.some((variant) => sameName(value, variant))
          ? Promise.resolve(false)
          : add(rule.name, value)
      }
    />
  );
}

export function Names() {
  const names = useQuery({
    queryKey: ["names"],
    queryFn: () => api<Names>("/api/names"),
  });
  const [composite, setComposite] = useState(() => readStorage(compositeKey));
  const [main, setMain] = useState(() => readStorage(mainKey));
  const [groups, setGroups] = useState(readGroups);
  const [expanded, setExpanded] = useState(() => readGroups()[0] || "");
  const [busy, setBusy] = useState(false);
  const changing = useRef(false);
  const [error, setError] = useState<Error>();
  function saveGroups(next: string[]) {
    setGroups(next);
    writeStorage(groupsKey, JSON.stringify(next));
    writeStorage(storageKey, "");
  }
  function clearGroupDraft(name: string) {
    saveGroups(groups.filter((group) => !sameName(group, name)));
    writeStorage(`${storageKey}/${name}`, "");
    if (sameName(expanded, name)) setExpanded("");
  }
  async function change(rule: NameRule, remove = false, variant?: string) {
    if (changing.current || !rule.name.trim()) return false;
    changing.current = true;
    setBusy(true);
    setError(undefined);
    try {
      if (remove) {
        await api(
          `/api/names?${new URLSearchParams({ name: rule.name, dry_run: "false", ...(variant ? { variant } : {}) })}`,
          { method: "DELETE" },
        );
        if (!variant) clearGroupDraft(rule.name);
      } else {
        await api("/api/names", json("PUT", { ...rule, dry_run: false }));
      }
      await queryClient.invalidateQueries();
      return true;
    } catch (failure) {
      setError(failure instanceof Error ? failure : new Error(String(failure)));
      return false;
    } finally {
      changing.current = false;
      setBusy(false);
    }
  }
  if (names.isPending)
    return (
      <Loading text="Loading artists…" className="artist-names-loading">
        <div className="artist-names">
          {[
            [
              "Composite names",
              "Keep these names together instead of splitting them into separate artists.",
            ],
            [
              "Name variants",
              "Variants resolve to one main artist name throughout your library.",
            ],
          ].map(([title, help]) => (
            <section className="name-section" key={title}>
              <header>
                <h2>{title}</h2>
                <p>{help}</p>
              </header>
              <div className="name-list">
                <div className="name-row">
                  <Skeleton className="h-4 w-40 max-w-full" />
                  <Skeleton className="size-8" />
                </div>
              </div>
              <div className="name-form">
                <Skeleton className="h-4 w-24" />
                <Skeleton className="h-10 w-full" />
              </div>
            </section>
          ))}
        </div>
      </Loading>
    );
  if (names.error)
    return <Failure error={names.error} retry={() => void names.refetch()} />;
  const composites = names.data.items
    .filter((rule) => !rule.variants.length)
    .sort((a, b) => compareNames(a.name, b.name));
  const merged = names.data.items.filter((rule) => rule.variants.length);
  const displayedGroups = [
    ...merged,
    ...groups
      .filter((name) => !merged.some((rule) => sameName(rule.name, name)))
      .map((name) => ({ name, variants: [] })),
  ].sort((a, b) => compareNames(a.name, b.name));
  return (
    <div className="artist-names">
      <section
        className="name-section"
        aria-labelledby="composite-names-heading"
      >
        <header>
          <h2 id="composite-names-heading">Composite names</h2>
          <p>
            Keep these names together instead of splitting them into separate
            artists.
          </p>
        </header>
        {!!composites.length && (
          <ul className="name-list">
            {composites.map((rule) => (
              <li key={rule.name}>
                <NameRow
                  name={rule.name}
                  busy={busy}
                  error={error}
                  remove={() => change(rule, true)}
                />
              </li>
            ))}
          </ul>
        )}
        <form
          className="name-form"
          onSubmit={(event) => {
            event.preventDefault();
            void change({ name: composite.trim(), variants: [] }).then(
              (changed) => {
                if (changed) {
                  setComposite("");
                  writeStorage(compositeKey, "");
                }
              },
            );
          }}
        >
          <Label htmlFor="artist-composite-name">Artist name</Label>
          <InputGroup>
            <InputGroupInput
              id="artist-composite-name"
              value={composite}
              maxLength={200}
              disabled={busy}
              placeholder="e.g. Chase & Status"
              onKeyDown={(event) => {
                if (event.key === "Enter" && event.nativeEvent.isComposing)
                  event.preventDefault();
              }}
              onChange={(event) => {
                setComposite(event.target.value);
                writeStorage(compositeKey, event.target.value);
              }}
            />
            <AddButton label="Add name" disabled={busy || !composite.trim()} />
          </InputGroup>
        </form>
      </section>
      <section className="name-section" aria-labelledby="name-variants-heading">
        <header>
          <h2 id="name-variants-heading">Name variants</h2>
          <p>
            Variants resolve to one main artist name throughout your library.
          </p>
        </header>
        <Accordion
          type="single"
          collapsible
          value={expanded}
          onValueChange={setExpanded}
          className="name-groups"
        >
          {displayedGroups.map((rule) => (
            <AccordionItem
              key={rule.name}
              value={rule.name}
              className="name-group"
            >
              <NameRow
                name={rule.name}
                busy={busy}
                label={`Remove name group ${rule.name}`}
                description="This removes the main name and all its variant mappings from these settings. Your tracks will remain in your library."
                error={error}
                remove={async () => {
                  if (rule.variants.length) return change(rule, true);
                  clearGroupDraft(rule.name);
                  return true;
                }}
              >
                <div className="min-w-0 flex-1">
                  <AccordionTrigger
                    disabled={busy}
                    className="name-group-trigger"
                    aria-label={`Variants for ${rule.name}`}
                  >
                    <span className="name-group-heading">
                      <strong>{rule.name}</strong>
                      <Badge variant="secondary">Main name</Badge>
                    </span>
                  </AccordionTrigger>
                </div>
              </NameRow>
              <AccordionContent className="name-group-content">
                {!!rule.variants.length && (
                  <ul className="name-variants">
                    {[...rule.variants].sort(compareNames).map((variant) => (
                      <li key={variant}>
                        <NameRow
                          name={variant}
                          busy={busy}
                          label={`Remove variant ${variant}`}
                          description={`“${variant}” will no longer resolve to “${rule.name}”. Your tracks will remain in your library.`}
                          error={error}
                          remove={() => change(rule, true, variant)}
                        />
                      </li>
                    ))}
                  </ul>
                )}
                {!rule.variants.length && (
                  <p className="name-draft-hint">
                    Add a variant to save this group.
                  </p>
                )}
                <div className="name-group-form">
                  <VariantForm
                    rule={rule}
                    people={names.data.people}
                    busy={busy}
                    add={async (name, variant) => {
                      const saved = await change({ name, variants: [variant] });
                      if (saved)
                        saveGroups(
                          groups.filter((group) => !sameName(group, name)),
                        );
                      return saved;
                    }}
                  />
                </div>
              </AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
        <NameSearch
          label="Main name"
          action="Add name group"
          value={main}
          busy={busy}
          edit={(value) => {
            setMain(value);
            writeStorage(mainKey, value);
          }}
          people={names.data.people.filter(
            (person) =>
              !displayedGroups.some((rule) => sameName(rule.name, person.name)),
          )}
          add={(name) => {
            const existing = displayedGroups.find((rule) =>
              sameName(rule.name, name),
            );
            if (!existing) saveGroups([...groups, name]);
            setExpanded(existing?.name || name);
            return Promise.resolve(true);
          }}
        />
      </section>
      {error && <Failure error={error} />}
    </div>
  );
}

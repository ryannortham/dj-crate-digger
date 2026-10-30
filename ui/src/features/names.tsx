import {
  EditableList,
  EditableListRows,
  EditableListItem,
  EditableListRow,
  EditableListAddRow,
  EditableListAddField,
  EditableListTree,
  EditableListBranch,
  EditableListTreeAdd,
  EditableListGroups,
  EditableListGroup,
  EditableListTrigger,
  EditableListContent,
  ListActionButton,
} from "@/components/editable-list";
import { Skeleton } from "@/components/ui/skeleton";
import { useId, useRef, useState, Fragment, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, json, queryClient, readStorage, writeStorage } from "@/lib/api";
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
import { Input } from "@/components/ui/input";
import { ItemSeparator } from "@/components/ui/item";
import { validateName } from "@/lib/name-validation";
import { showErrorToast } from "@/components/error-toast";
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

function NameRow({
  name,
  busy,
  remove,
  label = `Remove ${name}`,
  description = "This name will no longer be kept together as a single artist. Your tracks will remain in your library.",
  error,
  children,
  listItem = false,
}: {
  name: string;
  busy: boolean;
  remove: () => Promise<boolean>;
  label?: string;
  description?: string;
  error?: Error;
  children?: ReactNode;
  listItem?: boolean;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <EditableListItem role={listItem ? "listitem" : undefined}>
      <EditableListRow
        aria-label={`Actions for ${name}`}
        action={
          <AlertDialog
            open={confirming}
            onOpenChange={(value) => {
              if (!busy) setConfirming(value);
            }}
          >
            <AlertDialogTrigger asChild>
              <ListActionButton
                kind="remove"
                disabled={busy}
                aria-label={label}
              />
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
        }
      >
        {children || name}
      </EditableListRow>
    </EditableListItem>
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
      if (await add(validateName(name, 200, "Artist name"))) {
        edit("");
        setSuggesting(false);
      }
    } catch (failure) {
      showErrorToast(failure instanceof Error ? failure : String(failure));
    } finally {
      pending.current = false;
    }
  }
  const hasSuggestions = suggesting && !!value.trim();
  return (
    <EditableListAddRow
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
        className="editable-list-search"
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget))
            setSuggesting(false);
        }}
      >
        <EditableListAddField
          actionLabel={action}
          disabled={busy || !value.trim()}
        >
          <CommandInput
            aria-labelledby={`${id}-label`}
            variant="plain"
            value={value}
            maxLength={200}
            placeholder={
              label === "Primary name"
                ? "Add a primary artist…"
                : "Add a variant…"
            }
            readOnly={busy}
            onFocus={() => setSuggesting(!!value.trim())}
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
        </EditableListAddField>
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
    </EditableListAddRow>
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
      rule = {
        name: validateName(rule.name, 200, "Artist name"),
        variants: rule.variants.map((value) =>
          validateName(value, 200, "Artist variant"),
        ),
      };
      if (variant !== undefined)
        variant = validateName(variant, 200, "Artist variant");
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
              "Groups and duos",
              "Keep these names together instead of splitting them into separate artists.",
            ],
            [
              "Name variants",
              "Variants resolve to one primary artist name throughout your library.",
            ],
          ].map(([title, help]) => (
            <section className="name-section" key={title}>
              <header>
                <h2>{title}</h2>
                <p>{help}</p>
              </header>
              <div className="editable-list-rows">
                <div className="editable-list-row">
                  <Skeleton className="h-4 w-40 max-w-full" />
                  <Skeleton className="size-8" />
                </div>
              </div>
              <div className="editable-list-form editable-list-add-row">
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
          <h2 id="composite-names-heading">Groups and duos</h2>
          <p>
            Keep these names together instead of splitting them into separate
            artists.
          </p>
        </header>
        <EditableList>
          {!!composites.length && (
            <EditableListRows aria-label="Groups and duos">
              {composites.map((rule, index) => (
                <Fragment key={rule.name}>
                  {index > 0 && <ItemSeparator />}
                  <NameRow
                    listItem
                    name={rule.name}
                    busy={busy}
                    error={error}
                    remove={() => change(rule, true)}
                  />
                </Fragment>
              ))}
            </EditableListRows>
          )}
          <EditableListAddRow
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
            <EditableListAddField
              actionLabel="Add artist"
              disabled={busy || !composite.trim()}
            >
              <Input
                id="artist-composite-name"
                value={composite}
                maxLength={200}
                disabled={busy}
                placeholder="Add a group or duo…"
                onKeyDown={(event) => {
                  if (event.key === "Enter" && event.nativeEvent.isComposing)
                    event.preventDefault();
                }}
                onChange={(event) => {
                  setComposite(event.target.value);
                  writeStorage(compositeKey, event.target.value);
                }}
              />
            </EditableListAddField>
          </EditableListAddRow>
        </EditableList>
      </section>
      <section className="name-section" aria-labelledby="name-variants-heading">
        <header>
          <h2 id="name-variants-heading">Name variants</h2>
          <p>
            Variants resolve to one primary artist name throughout your library.
          </p>
        </header>
        <EditableList>
          <EditableListGroups
            type="single"
            collapsible
            value={expanded}
            onValueChange={setExpanded}
          >
            {displayedGroups.map((rule) => (
              <EditableListGroup key={rule.name} value={rule.name}>
                <NameRow
                  name={rule.name}
                  busy={busy}
                  label={`Remove name group ${rule.name}`}
                  description="This removes the primary name and all its variant mappings from these settings. Your tracks will remain in your library."
                  error={error}
                  remove={async () => {
                    if (rule.variants.length) return change(rule, true);
                    clearGroupDraft(rule.name);
                    return true;
                  }}
                >
                  <div className="min-w-0 flex-1">
                    <EditableListTrigger
                      disabled={busy}

                      aria-label={`Variants for ${rule.name}`}
                    >
                      <span className="editable-list-heading">
                        <strong>{rule.name}</strong>
                      </span>
                    </EditableListTrigger>
                  </div>
                </NameRow>
                <EditableListContent>
                  {!!rule.variants.length && (
                    <EditableListTree>
                      {[...rule.variants].sort(compareNames).map((variant) => (
                        <EditableListBranch key={variant}>
                          <NameRow
                            name={variant}
                            busy={busy}
                            label={`Remove variant ${variant}`}
                            description={`“${variant}” will no longer resolve to “${rule.name}”. Your tracks will remain in your library.`}
                            error={error}
                            remove={() => change(rule, true, variant)}
                          />
                        </EditableListBranch>
                      ))}
                    </EditableListTree>
                  )}
                  {!rule.variants.length && (
                    <p className="name-draft-hint">
                      Add a variant to save this group.
                    </p>
                  )}
                  <EditableListTreeAdd>
                    <VariantForm
                      rule={rule}
                      people={names.data.people}
                      busy={busy}
                      add={async (name, variant) => {
                        const saved = await change({
                          name,
                          variants: [variant],
                        });
                        if (saved)
                          saveGroups(
                            groups.filter((group) => !sameName(group, name)),
                          );
                        return saved;
                      }}
                    />
                  </EditableListTreeAdd>
                </EditableListContent>
              </EditableListGroup>
            ))}
          </EditableListGroups>
          <NameSearch
            label="Primary name"
            action="Add name group"
            value={main}
            busy={busy}
            edit={(value) => {
              setMain(value);
              writeStorage(mainKey, value);
            }}
            people={names.data.people.filter(
              (person) =>
                !displayedGroups.some((rule) =>
                  sameName(rule.name, person.name),
                ),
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
        </EditableList>
      </section>
      {error && <Failure error={error} />}
    </div>
  );
}

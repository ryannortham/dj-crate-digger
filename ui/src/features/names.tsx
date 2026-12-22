import { MobilePanel } from "@/components/screen";
import { GroupingSection, useGroupSearch } from "@/components/grouping-section";
import { ArtistSearch } from "@/components/artist-search";
import type { Person } from "@/lib/types";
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
import { useId, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { queryClient, readStorage, writeStorage } from "@/lib/api";
import {
  editNames,
  loadNames,
  type NameRule,
  type NamesData,
} from "@/lib/names";
import { showRemovalToast } from "@/components/removal-toast";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Input } from "@/components/ui/input";
import { validateName } from "@/lib/name-validation";
import { showErrorToast } from "@/components/error-toast";
import { toast } from "@/components/ui/toast";
import { Label } from "@/components/ui/label";
import { Failure } from "@/components/shared";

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
  children,
  listItem = false,
}: {
  name: string;
  busy: boolean;
  remove: () => void;
  label?: string;
  children?: ReactNode;
  listItem?: boolean;
}) {
  return (
    <EditableListItem role={listItem ? "listitem" : undefined}>
      <EditableListRow
        aria-label={`Actions for ${name}`}
        action={
          <ListActionButton
            kind="remove"
            disabled={busy}
            aria-label={label}
            onClick={remove}
          />
        }
      >
        {children || name}
      </EditableListRow>
    </EditableListItem>
  );
}

function VariantSearch({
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
  people: NamesData["people"];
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
            placeholder="Add another name…"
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
  people: NamesData["people"];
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
    <VariantSearch
      label="Add another name"
      action={`Add another name to ${rule.name}`}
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
  const mainId = useId();
  const names = useQuery({
    queryKey: ["names"],
    queryFn: ({ signal }) => loadNames(signal),
  });
  const [composite, setComposite] = useState(() => readStorage(compositeKey));
  const [compositeInvalid, setCompositeInvalid] = useState(false);
  const [main, setMain] = useState(() => readStorage(mainKey));
  const { data: groups } = useQuery({
    queryKey: [groupsKey],
    queryFn: readGroups,
    initialData: readGroups,
    enabled: false,
  });
  const [expanded, setExpanded] = useState(() => readGroups()[0] || "");
  const [busy, setBusy] = useState(false);
  const changing = useRef(false);
  const [error, setError] = useState<Error>();
  function saveGroups(next: string[]) {
    queryClient.setQueryData([groupsKey], next);
    writeStorage(groupsKey, JSON.stringify(next));
    writeStorage(storageKey, "");
  }
  function clearGroupDraft(name: string) {
    saveGroups(groups.filter((group) => !sameName(group, name)));
    writeStorage(`${storageKey}/${name}`, "");
    if (sameName(expanded, name)) setExpanded("");
  }
  async function change(rule: NameRule) {
    if (changing.current || !rule.name.trim()) return false;
    changing.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await editNames(rule);
      return true;
    } catch (failure) {
      setError(failure instanceof Error ? failure : new Error(String(failure)));
      return false;
    } finally {
      changing.current = false;
      setBusy(false);
    }
  }
  function removeName(rule: NameRule, variant?: string, draftOnly = false) {
    const key = `${storageKey}/${rule.name}`;
    const draft = readStorage(key);
    const wasDraft = groups.some((name) => sameName(name, rule.name));
    const wasExpanded = sameName(expanded, rule.name);
    function restoreDraft() {
      if (draft && !readStorage(key)) writeStorage(key, draft);
      if (wasDraft || draftOnly) {
        const current = readGroups();
        saveGroups(
          current.some((name) => sameName(name, rule.name))
            ? current
            : [...current, rule.name],
        );
      }
      if (wasExpanded) setExpanded(rule.name);
    }
    if (!variant) clearGroupDraft(rule.name);
    const removal = draftOnly
      ? Promise.resolve(true)
      : editNames(rule, true, variant).then(
          () => true,
          (failure: unknown) => {
            restoreDraft();
            showErrorToast(
              failure instanceof Error ? failure : String(failure),
              {
                title: "Couldn’t remove artist name",
                retry: () => removeName(rule, variant),
              },
            );
            return false;
          },
        );
    showRemovalToast(`${variant || rule.name} removed`, removal, (after) => {
      restoreDraft();
      return draftOnly
        ? Promise.resolve()
        : editNames(
            variant ? { name: rule.name, variants: [variant] } : rule,
            false,
            undefined,
            after,
          );
    });
  }
  const composites = (names.data?.items ?? [])
    .filter((rule) => !rule.variants.length)
    .sort((a, b) => compareNames(a.name, b.name));
  const merged = (names.data?.items ?? []).filter(
    (rule) => rule.variants.length,
  );
  const displayedGroups = [
    ...merged,
    ...groups
      .filter((name) => !merged.some((rule) => sameName(rule.name, name)))
      .map((name) => ({ name, variants: [] })),
  ].sort((a, b) => compareNames(a.name, b.name));
  const search = useGroupSearch(
    "Search artists and aliases",
    displayedGroups,
    (rule) => [rule.name, ...rule.variants],
  );
  function addPrimary(person: Person) {
    if (busy || !person.name.trim()) return false;
    try {
      const name = validateName(person.name, 200, "Artist name");
      const existing = displayedGroups.find((rule) =>
        sameName(rule.name, name),
      );
      if (!existing) saveGroups([...groups, name]);
      search.clear();
      setExpanded(existing?.name || name);
      setMain("");
      writeStorage(mainKey, "");
      return true;
    } catch (failure) {
      showErrorToast(failure instanceof Error ? failure : String(failure));
      return false;
    }
  }
  return (
    <MobilePanel variant="stack" className="artist-names">
      <GroupingSection
        id="composite-names-heading"
        title="Groups and duos"
        help="Keep these names together instead of splitting them into separate artists."
        loading={names.isPending ? "Loading artists…" : undefined}
        error={names.error}
        retry={() => void names.refetch()}
      >
        <EditableList>
          {!!composites.length && (
            <EditableListRows aria-label="Groups and duos">
              {composites.map((rule) => (
                <NameRow
                  key={rule.name}
                  listItem
                  name={rule.name}
                  busy={busy}
                  remove={() => removeName(rule)}
                />
              ))}
            </EditableListRows>
          )}
          <EditableListAddRow
            onSubmit={(event) => {
              event.preventDefault();
              if (busy || !composite.trim()) return;
              let name: string;
              try {
                name = validateName(composite, 200, "Artist name");
              } catch (failure) {
                setCompositeInvalid(true);
                toast.add({
                  id: "composite-name-validation",
                  description:
                    failure instanceof Error
                      ? failure.message
                      : String(failure),
                  type: "warning",
                });
                return;
              }
              void change({ name, variants: [] }).then((changed) => {
                if (changed) {
                  setComposite("");
                  writeStorage(compositeKey, "");
                }
              });
            }}
          >
            <Label htmlFor="artist-composite-name">Artist name</Label>
            <EditableListAddField
              actionLabel="Add artist"
              disabled={busy || !composite.trim()}
              invalid={compositeInvalid}
            >
              <Input
                id="artist-composite-name"
                value={composite}
                aria-invalid={compositeInvalid || undefined}
                maxLength={200}
                disabled={busy}
                placeholder="Add a group or duo…"
                onKeyDown={(event) => {
                  if (event.key === "Enter" && event.nativeEvent.isComposing)
                    event.preventDefault();
                }}
                onChange={(event) => {
                  setCompositeInvalid(false);
                  toast.close("composite-name-validation");
                  setComposite(event.target.value);
                  writeStorage(compositeKey, event.target.value);
                }}
              />
            </EditableListAddField>
          </EditableListAddRow>
        </EditableList>
      </GroupingSection>
      <GroupingSection
        id="name-variants-heading"
        title="Merge artists"
        help="Choose the artist name shown in your library, then add other names used for the same artist."
        loading={names.isPending ? "Loading artists…" : undefined}
        error={names.error}
        retry={() => void names.refetch()}
      >
        {search.field}
        <EditableList>
          <EditableListGroups
            type="single"
            collapsible
            value={expanded}
            onValueChange={setExpanded}
          >
            {displayedGroups.map((rule) => (
              <EditableListGroup
                key={rule.name}
                value={rule.name}
                hidden={search.hidden(rule)}
              >
                <NameRow
                  name={rule.name}
                  busy={busy}
                  label={`Remove name group ${rule.name}`}
                  remove={() =>
                    removeName(rule, undefined, !rule.variants.length)
                  }
                >
                  <div className="min-w-0 flex-1">
                    <EditableListTrigger
                      disabled={busy || search.hidden(rule)}
                      aria-label={`Other names for ${rule.name}`}
                    >
                      <span className="editable-list-heading">
                        <span>
                          <strong>{rule.name}</strong>
                        </span>
                        <span className="editable-list-stat">
                          <span className="text-muted-foreground">
                            Other names:
                          </span>{" "}
                          <span className="fact-value">
                            {rule.variants.length}
                          </span>
                        </span>
                        <span className="editable-list-stat">
                          <span className="text-muted-foreground">Tracks:</span>{" "}
                          <span className="fact-value">
                            {names.data?.track_counts
                              ? (
                                  names.data.track_counts[rule.name] ?? 0
                                ).toLocaleString("en-GB")
                              : "—"}
                          </span>
                        </span>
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
                            label={`Remove other name ${variant}`}
                            remove={() => removeName(rule, variant)}
                          />
                        </EditableListBranch>
                      ))}
                    </EditableListTree>
                  )}
                  {!rule.variants.length && (
                    <p className="name-draft-hint">
                      Add another name to save this group.
                    </p>
                  )}
                  <EditableListTreeAdd>
                    <VariantForm
                      rule={rule}
                      people={names.data?.people ?? []}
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
          <EditableListAddRow
            onSubmit={(event) => {
              event.preventDefault();
              void addPrimary({ name: main });
            }}
          >
            <Label htmlFor={mainId}>Artist</Label>
            <ArtistSearch
              id={mainId}
              inputVariant="plain"
              label="Artist"
              placeholder="Add an artist…"
              text={main}
              onTextChange={(value) => {
                setMain(value);
                writeStorage(mainKey, value);
              }}
              disabled={busy}
              selected={[]}
              exclude={displayedGroups.map((rule) => rule.name)}
              add={addPrimary}
              inputWrapper={(input) => (
                <EditableListAddField
                  actionLabel="Add name group"
                  disabled={busy || !main.trim()}
                >
                  {input}
                </EditableListAddField>
              )}
            />
          </EditableListAddRow>
        </EditableList>
      </GroupingSection>
      {error && <Failure error={error} />}
    </MobilePanel>
  );
}

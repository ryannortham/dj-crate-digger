import {
  EditableList,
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
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, json, queryClient, readStorage, writeStorage } from "@/lib/api";
import { useAutosave } from "@/hooks/use-autosave";
import { Input } from "@/components/ui/input";
import { validateName } from "@/lib/name-validation";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { toast } from "@/components/ui/toast";
import { showErrorToast } from "@/components/error-toast";
import { Failure, Loading, SaveFeedback } from "@/components/shared";

interface Bucket {
  id: number;
  name: string;
  state: string;
  kind: string;
  tracks: number;
}
interface Concept {
  id: number;
  name: string;
  bucket_id: number | null;
  excluded: boolean;
  recordings: number;
  artists: number;
  ready: boolean;
}
interface Catalogue {
  buckets: Bucket[];
  concepts: Concept[];
  aliases: { alias_key: string; scope: string; concept_id: number }[];
  parents: { child_id: number; parent_id: number }[];
}
const catalogue = () => api<Catalogue>("/api/genres");
async function edit(resource: string, values: object, remove = false) {
  if ("name" in values) {
    if (typeof values.name !== "string")
      throw new Error("Genre name must be text.");
    values = { ...values, name: validateName(values.name, 120, "Genre name") };
  }
  const result = await api<Catalogue>(
    "/api/genres",
    json(remove ? "DELETE" : "PATCH", { resource, values }),
  );
  queryClient.setQueryData(["genres"], result);
  await queryClient.invalidateQueries({ queryKey: ["track"] });
}
function TextSetting({
  id,
  label,
  initial,
  save,
}: {
  id: string;
  label: string;
  initial: string;
  save: (value: string) => Promise<void>;
}) {
  const draft = useAutosave(`genre/${id}`, initial, async (value) => {
    await save(String(value));
    return value;
  });
  const props = {
    id,
    value: String(draft.value),
    onBlur: () => void draft.flush(),
    onChange: (event: React.ChangeEvent<HTMLInputElement>) =>
      draft.edit(event.target.value),
  };
  return (
    <div className="genre-field">
      <Label htmlFor={id}>{label}</Label>
      <Input {...props} type="text" maxLength={120} />
      <SaveFeedback {...draft} retry={() => void draft.flush()} />
    </div>
  );
}

type Change = (
  resource: string,
  values: object,
  remove?: boolean,
) => Promise<boolean>;
const normalise = (name: string) => name.trim().toLocaleLowerCase();
const compare = new Intl.Collator("en", { sensitivity: "base", numeric: true })
  .compare;
interface Variant {
  name: string;
  scope?: string;
  conceptId: number;
  alias: boolean;
}
function variantsFor(data: Catalogue, bucket: Bucket): Variant[] {
  const members = data.concepts.filter(
    (c) => c.bucket_id === bucket.id && !c.excluded,
  );
  return members
    .flatMap((c) => [
      ...(normalise(c.name) === normalise(bucket.name)
        ? []
        : [{ name: c.name, conceptId: c.id, alias: false }]),
      ...data.aliases
        .filter(
          (a) =>
            a.concept_id === c.id &&
            (a.scope || normalise(a.alias_key) !== normalise(bucket.name)),
        )
        .map((a) => ({
          name: a.alias_key,
          scope: a.scope,
          conceptId: c.id,
          alias: true,
        })),
    ])
    .sort((a, b) => compare(a.name, b.name));
}
function AddForm({
  id,
  label,
  action,
  busy,
  submit,
  placeholder,
}: {
  id: string;
  label: string;
  action: string;
  busy: boolean;
  submit: (value: string) => Promise<boolean>;
  placeholder?: string;
}) {
  const [value, setValue] = useState(() => readStorage(id));
  const pending = useRef(false);
  return (
    <EditableListAddRow
      onSubmit={(event) => {
        event.preventDefault();
        if (busy || pending.current || !value.trim()) return;
        pending.current = true;
        void submit(value.trim())
          .then((saved) => {
            if (saved) {
              setValue("");
              writeStorage(id, "");
            }
          })
          .finally(() => {
            pending.current = false;
          });
      }}
    >
      <Label htmlFor={id}>{label}</Label>
      <EditableListAddField
        actionLabel={action}
        disabled={busy || !value.trim()}
      >
        <Input
          id={id}
          value={value}
          maxLength={120}
          disabled={busy}
          placeholder={placeholder}
          onKeyDown={(event) => {
            if (event.key === "Enter" && event.nativeEvent.isComposing)
              event.preventDefault();
          }}
          onChange={(event) => {
            setValue(event.target.value);
            writeStorage(id, event.target.value);
          }}
        />
      </EditableListAddField>
    </EditableListAddRow>
  );
}
function removalToast(title: string, resource: string, values: object) {
  let pending = false;
  let errorId: string | undefined;
  const id = toast.add({
    description: title,
    type: "success",
    timeout: 10000,
    actionProps: {
      children: "Undo",
      onClick: () => void undo(),
    },
  });
  async function undo() {
    if (pending) return;
    pending = true;
    try {
      await edit(resource, values);
      toast.close(id);
      if (errorId) toast.close(errorId);
    } catch (failure) {
      errorId = showErrorToast(
        failure instanceof Error ? failure : String(failure),
        {
          title: "Couldn’t undo removal",
          retry: () => void undo(),
        },
      );
    } finally {
      pending = false;
    }
  }
}
function GenreRow({
  bucket,
  data,
  busy,
  change,
}: {
  bucket: Bucket;
  data: Catalogue;
  busy: boolean;
  change: Change;
}) {
  const variants = variantsFor(data, bucket);
  return (
    <EditableListGroup value={String(bucket.id)} className="genre-bucket">
      <EditableListRow
        aria-label={`Actions for ${bucket.name}`}
        action={
          <ListActionButton
            kind="remove"
            disabled={busy}
            aria-label={`Remove genre ${bucket.name}`}
            onClick={() => {
              void change("bucket", { id: bucket.id }, true).then((saved) => {
                if (saved)
                  removalToast(`${bucket.name} removed`, "bucket", {
                    id: bucket.id,
                    state: "active",
                  });
              });
            }}
          />
        }
      >
        <div className="min-w-0 flex-1">
          <EditableListTrigger aria-label={`Variants for ${bucket.name}`}>
            <span className="editable-list-heading">
              <strong>{bucket.name}</strong>
              <Badge variant="secondary">
                {variants.length}{" "}
                {variants.length === 1 ? "variant" : "variants"}
              </Badge>
              <span className="text-sm text-muted-foreground">
                {bucket.tracks} {bucket.tracks === 1 ? "track" : "tracks"}
              </span>
            </span>
          </EditableListTrigger>
        </div>
      </EditableListRow>
      <EditableListContent>
        {!!variants.length && (
          <EditableListTree aria-label={`Variants mapped to ${bucket.name}`}>
            {variants.map((v) => (
              <EditableListBranch
                key={`${v.alias}/${v.conceptId}/${v.scope}/${v.name}`}
              >
                <EditableListRow
                  aria-label={`Actions for ${v.name}`}
                  action={
                    <ListActionButton
                      kind="remove"
                      disabled={busy}
                      aria-label={`Remove variant ${v.name}`}
                      onClick={() => {
                        const resource = v.alias ? "alias" : "group";
                        const values = v.alias
                          ? { name: v.name, scope: v.scope || "" }
                          : { concept_id: v.conceptId };
                        void change(resource, values, true).then((saved) => {
                          if (saved)
                            removalToast(`${v.name} removed`, resource, {
                              ...values,
                              ...(v.alias
                                ? { concept_id: v.conceptId }
                                : { bucket_id: bucket.id }),
                            });
                        });
                      }}
                    />
                  }
                >
                  <span className="min-w-0 break-words">
                    {v.name}
                    {v.scope && (
                      <span className="ml-2 text-sm text-muted-foreground">
                        {v.scope}
                      </span>
                    )}
                  </span>
                </EditableListRow>
                {!v.alias &&
                  data.aliases.some((a) => a.concept_id === v.conceptId) && (
                    <p className="genre-variant-note">
                      Removing this mapping also unmaps its spelling variants.
                    </p>
                  )}
              </EditableListBranch>
            ))}
          </EditableListTree>
        )}
        <EditableListTreeAdd>
          <AddForm
            id={`genre-variant-${bucket.id}`}
            label="Add a variant"
            action={`Add variant to ${bucket.name}`}
            placeholder="Add a variant…"
            busy={busy}
            submit={(name) => change("group", { name, bucket_id: bucket.id })}
          />
        </EditableListTreeAdd>
        <div className="name-group-form genre-editor">
          {!variants.length && (
            <p className="text-muted-foreground">No variants yet.</p>
          )}

          <p className="text-sm text-muted-foreground">
            Adding an existing genre combines its tracks and variants here.
          </p>
          <TextSetting
            id={`bucket-${bucket.id}-name`}
            label="Genre name"
            initial={bucket.name}
            save={(name) => edit("bucket", { id: bucket.id, name })}
          />
        </div>
      </EditableListContent>
    </EditableListGroup>
  );
}
export function Genres() {
  const query = useQuery({
    queryKey: ["genres"],
    queryFn: catalogue,
    refetchOnMount: "always",
    refetchInterval: 5000,
  });
  const [expanded, setExpanded] = useState("");
  const [busy, setBusy] = useState(false);
  const changing = useRef(false);
  const [error, setError] = useState<Error>();
  async function change(resource: string, values: object, remove = false) {
    if (changing.current) return false;
    changing.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await edit(resource, values, remove);
      return true;
    } catch (failure) {
      setError(failure instanceof Error ? failure : new Error(String(failure)));
      return false;
    } finally {
      changing.current = false;
      setBusy(false);
    }
  }
  if (query.isPending)
    return (
      <Loading text="Loading genres…">
        <div className="artist-names">
          <section className="name-section">
            <header>
              <h2>Approved genres</h2>
              <p>
                Variants resolve to the approved genre shown on your tracks.
              </p>
            </header>
            <Skeleton className="h-10 w-full" />
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-14 w-full" />
            ))}
          </section>
        </div>
      </Loading>
    );
  if (query.error)
    return <Failure error={query.error} retry={() => void query.refetch()} />;
  const data = query.data;
  const active = data.buckets
    .filter((b) => b.state === "active")
    .sort((a, b) => compare(a.name, b.name));
  return (
    <div className="artist-names genre-settings">
      <section
        className="name-section"
        aria-labelledby="approved-genres-heading"
      >
        <header>
          <h2 id="approved-genres-heading">Approved genres</h2>
          <p>Variants resolve to the approved genre shown on your tracks.</p>
        </header>

        {!active.length && (
          <p className="text-muted-foreground">
            Add your first approved genre, then add the variants that should
            resolve to it.
          </p>
        )}
        <EditableList>
          <EditableListGroups
            type="single"
            collapsible
            value={expanded}
            onValueChange={setExpanded}
          >
            {active.map((bucket) => (
              <GenreRow
                key={bucket.id}
                bucket={bucket}
                data={data}
                busy={busy}
                change={change}
              />
            ))}
          </EditableListGroups>
          <AddForm
            id="genre-new-name"
            label="New genre"
            action="Add genre"
            placeholder="Add a genre…"
            busy={busy}
            submit={async (name) => {
              const saved = await change("bucket", { name });
              if (saved) {
                const updated = queryClient.getQueryData<Catalogue>(["genres"]);
                setExpanded(
                  String(
                    updated?.buckets.find(
                      (b) => normalise(b.name) === normalise(name),
                    )?.id || "",
                  ),
                );
              }
              return saved;
            }}
          />
        </EditableList>
      </section>
      {error && <Failure error={error} />}
    </div>
  );
}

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
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, Pencil, X } from "lucide-react";
import { queryClient, readStorage, writeStorage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { TextInputGroup } from "@/components/text-input-group";
import { Input } from "@/components/ui/input";
import {
  editGenres,
  loadGenres,
  genreKey,
  type Bucket,
  type Catalogue,
  type GenreResource,
  type GenreValues,
} from "@/lib/genres";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { showRemovalToast } from "@/components/removal-toast";
import { showErrorToast } from "@/components/error-toast";
import { Failure, Loading } from "@/components/shared";

type Change = (
  resource: GenreResource,
  values: GenreValues,
  remove?: boolean,
) => Promise<boolean>;
async function change(
  resource: GenreResource,
  values: GenreValues,
  remove = false,
) {
  try {
    await editGenres(resource, values, remove);
    return true;
  } catch (error) {
    showErrorToast(error instanceof Error ? error : String(error), {
      title: "Couldn’t save genre changes",
      retry: () => void change(resource, values, remove),
    });
    return false;
  }
}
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
  submit,
  placeholder,
}: {
  id: string;
  label: string;
  action: string;
  submit: (value: string) => Promise<boolean>;
  placeholder?: string;
}) {
  const [value, setValue] = useState(() => readStorage(id));
  const version = useRef(0);
  return (
    <EditableListAddRow
      onSubmit={(event) => {
        event.preventDefault();
        const submitted = value.trim();
        if (!submitted) return;
        const submittedVersion = ++version.current;
        setValue("");
        writeStorage(id, "");
        void submit(submitted).then((saved) => {
          if (
            !saved &&
            version.current === submittedVersion &&
            !readStorage(id)
          ) {
            setValue(submitted);
            writeStorage(id, submitted);
          }
        });
      }}
    >
      <Label htmlFor={id}>{label}</Label>
      <EditableListAddField actionLabel={action} disabled={!value.trim()}>
        <Input
          id={id}
          value={value}
          maxLength={120}
          placeholder={placeholder}
          onKeyDown={(event) => {
            if (event.key === "Enter" && event.nativeEvent.isComposing)
              event.preventDefault();
          }}
          onChange={(event) => {
            version.current++;
            setValue(event.target.value);
            writeStorage(id, event.target.value);
          }}
        />
      </EditableListAddField>
    </EditableListAddRow>
  );
}
function removalToast(
  title: string,
  resource: GenreResource,
  values: GenreValues,
  removal: Promise<boolean>,
) {
  showRemovalToast(title, removal, (after) =>
    editGenres(resource, values, false, after),
  );
}
function GenreRow({
  bucket,
  data,
  change,
}: {
  bucket: Bucket;
  data: Catalogue;
  change: Change;
}) {
  const variants = variantsFor(data, bucket);
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(bucket.name);
  const editButton = useRef<HTMLButtonElement>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (renaming) {
      nameInput.current?.focus();
      nameInput.current?.select();
    }
  }, [renaming]);
  function finishRename() {
    setRenaming(false);
    requestAnimationFrame(() => editButton.current?.focus());
  }
  return (
    <EditableListGroup
      value={String(genreKey(bucket.id))}
      className="genre-bucket"
    >
      {renaming ? (
        <form
          className="editable-list-form"
          aria-label={`Rename genre ${bucket.name}`}
          onSubmit={(event) => {
            event.preventDefault();
            if (!name.trim()) return;
            void change("bucket", { id: bucket.id, name });
            finishRename();
          }}
        >
          <TextInputGroup className="editable-list-add-group">
            <Input
              ref={nameInput}
              aria-label="Genre name"
              maxLength={120}
              value={name}
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && event.nativeEvent.isComposing)
                  event.preventDefault();
                if (event.key === "Escape") {
                  event.preventDefault();
                  finishRename();
                }
              }}
            />
            <Button
              type="submit"
              variant="ghost"
              size="icon"
              className="list-action-button"
              aria-label="Save genre name"
              disabled={!name.trim()}
            >
              <Check />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="list-action-button"
              aria-label="Cancel rename"
              onClick={finishRename}
            >
              <X />
            </Button>
          </TextInputGroup>
        </form>
      ) : (
        <EditableListRow
          aria-label={`Actions for ${bucket.name}`}
          action={
            <>
              <Button
                ref={editButton}
                type="button"
                variant="ghost"
                size="icon"
                className="list-action-button"
                aria-label={`Rename genre ${bucket.name}`}
                onClick={() => {
                  setName(bucket.name);
                  setRenaming(true);
                }}
              >
                <Pencil />
              </Button>
              <ListActionButton
                kind="remove"
                aria-label={`Remove genre ${bucket.name}`}
                onClick={() => {
                  removalToast(
                    `${bucket.name} removed`,
                    "bucket",
                    { id: bucket.id, state: "active" },
                    change("bucket", { id: bucket.id }, true),
                  );
                }}
              />
            </>
          }
        >
          <div className="min-w-0 flex-1">
            <EditableListTrigger aria-label={`Variants for ${bucket.name}`}>
              <span className="editable-list-heading">
                <span>
                  <Badge
                    variant="secondary"
                    className="max-w-full whitespace-normal break-words"
                  >
                    {bucket.name}
                  </Badge>
                </span>
                <span className="editable-list-stat">
                  <span className="text-muted-foreground">Variants:</span>{" "}
                  <span className="tabular-nums">{variants.length}</span>
                </span>
                <span className="editable-list-stat">
                  <span className="text-muted-foreground">Tracks:</span>{" "}
                  <span className="tabular-nums">{bucket.tracks}</span>
                </span>
              </span>
            </EditableListTrigger>
          </div>
        </EditableListRow>
      )}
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
                      aria-label={`Remove variant ${v.name}`}
                      onClick={() => {
                        const resource = v.alias ? "alias" : "group";
                        const values = v.alias
                          ? { name: v.name, scope: v.scope || "" }
                          : { concept_id: v.conceptId };
                        removalToast(
                          `${v.name} removed`,
                          resource,
                          {
                            ...values,
                            ...(v.alias
                              ? { concept_id: v.conceptId }
                              : { bucket_id: bucket.id }),
                          },
                          change(resource, values, true),
                        );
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
            id={`genre-variant-${genreKey(bucket.id)}`}
            label="Add a variant"
            action={`Add variant to ${bucket.name}`}
            placeholder="Add a variant…"
            submit={(name) => change("group", { name, bucket_id: bucket.id })}
          />
        </EditableListTreeAdd>
      </EditableListContent>
    </EditableListGroup>
  );
}
export function Genres() {
  const query = useQuery({
    queryKey: ["genres"],
    queryFn: ({ signal }) => loadGenres(signal),
    refetchOnMount: "always",
  });
  const [expanded, setExpanded] = useState("");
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
                key={genreKey(bucket.id)}
                bucket={bucket}
                data={data}
                change={change}
              />
            ))}
          </EditableListGroups>
          <AddForm
            id="genre-new-name"
            label="New genre"
            action="Add genre"
            placeholder="Add a genre…"
            submit={(name) => {
              const saved = change("bucket", { name });
              const updated = queryClient.getQueryData<Catalogue>(["genres"]);
              const bucket = updated?.buckets.find(
                (b) =>
                  b.state === "active" && normalise(b.name) === normalise(name),
              );
              if (bucket) setExpanded(String(genreKey(bucket.id)));
              return saved;
            }}
          />
        </EditableList>
      </section>
    </div>
  );
}

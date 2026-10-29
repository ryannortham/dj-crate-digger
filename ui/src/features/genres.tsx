import { Skeleton } from "@/components/ui/skeleton";
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { api, json, queryClient, readStorage, writeStorage } from "@/lib/api";
import { useAutosave } from "@/hooks/use-autosave";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import {
  Accordion,
  AccordionItem,
  AccordionTrigger,
  AccordionContent,
} from "@/components/ui/accordion";
import {
  AlertDialog,
  AlertDialogTrigger,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogCancel,
  AlertDialogAction,
} from "@/components/ui/alert-dialog";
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
      <Input {...props} type="text" />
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
    <form
      className="name-form"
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
      <InputGroup>
        <InputGroupInput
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
        <InputGroupAddon align="inline-end" className="name-add-action">
          <InputGroupButton
            type="submit"
            size="icon-sm"
            aria-label={action}
            title={action}
            disabled={busy || !value.trim()}
          >
            <Plus />
          </InputGroupButton>
        </InputGroupAddon>
      </InputGroup>
    </form>
  );
}
function RemoveGenre({
  bucket,
  busy,
  change,
  error,
}: {
  bucket: Bucket;
  busy: boolean;
  change: Change;
  error?: Error;
}) {
  const [open, setOpen] = useState(false);
  return (
    <AlertDialog
      open={open}
      onOpenChange={(value) => {
        if (!busy) setOpen(value);
      }}
    >
      <AlertDialogTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          disabled={busy}
          aria-label={`Remove genre ${bucket.name}`}
          title={`Remove genre ${bucket.name}`}
        >
          <X />
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Remove {bucket.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            This genre will stop being used for track tags.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error && <Failure error={error} />}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={busy}
            onClick={(event) => {
              event.preventDefault();
              void change("bucket", { id: bucket.id }, true).then((saved) => {
                if (saved) setOpen(false);
              });
            }}
          >
            Remove
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
function GenreRow({
  bucket,
  data,
  busy,
  change,
  error,
}: {
  bucket: Bucket;
  data: Catalogue;
  busy: boolean;
  change: Change;
  error?: Error;
}) {
  const variants = variantsFor(data, bucket);
  return (
    <AccordionItem
      value={String(bucket.id)}
      className="name-group genre-bucket"
    >
      <div className="name-row">
        <div className="min-w-0 flex-1">
          <AccordionTrigger
            className="name-group-trigger"
            aria-label={`Variants for ${bucket.name}`}
          >
            <span className="name-group-heading">
              <strong>{bucket.name}</strong>
              <Badge variant="secondary">
                {variants.length}{" "}
                {variants.length === 1 ? "variant" : "variants"}
              </Badge>
              <span className="text-sm text-muted-foreground">
                {bucket.tracks} {bucket.tracks === 1 ? "track" : "tracks"}
              </span>
            </span>
          </AccordionTrigger>
        </div>
        <RemoveGenre
          bucket={bucket}
          busy={busy}
          change={change}
          error={error}
        />
      </div>
      <AccordionContent className="name-group-content">
        {!!variants.length && (
          <ul
            className="name-variants"
            aria-label={`Variants mapped to ${bucket.name}`}
          >
            {variants.map((v) => (
              <li key={`${v.alias}/${v.conceptId}/${v.scope}/${v.name}`}>
                <div className="name-row">
                  <span className="min-w-0 break-words">
                    {v.name}
                    {v.scope && (
                      <span className="ml-2 text-sm text-muted-foreground">
                        {v.scope}
                      </span>
                    )}
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    disabled={busy}
                    aria-label={`Remove variant ${v.name}`}
                    title={`Remove variant ${v.name}`}
                    onClick={() =>
                      void change(
                        v.alias ? "alias" : "group",
                        v.alias
                          ? { name: v.name, scope: v.scope || "" }
                          : { concept_id: v.conceptId },
                        true,
                      )
                    }
                  >
                    <X />
                  </Button>
                </div>
                {!v.alias &&
                  data.aliases.some((a) => a.concept_id === v.conceptId) && (
                    <p className="genre-variant-note">
                      Removing this mapping also unmaps its spelling variants.
                    </p>
                  )}
              </li>
            ))}
          </ul>
        )}
        <div className="name-group-form genre-editor">
          {!variants.length && (
            <p className="text-muted-foreground">No variants yet.</p>
          )}
          <AddForm
            id={`genre-variant-${bucket.id}`}
            label="Add a variant"
            action={`Add variant to ${bucket.name}`}
            placeholder="e.g. a provider spelling or subgenre"
            busy={busy}
            submit={(name) => change("group", { name, bucket_id: bucket.id })}
          />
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
      </AccordionContent>
    </AccordionItem>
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
        <AddForm
          id="genre-new-name"
          label="New genre"
          action="Add genre"
          placeholder="e.g. House"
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
        {!active.length && (
          <p className="text-muted-foreground">
            Add your first approved genre, then add the variants that should
            resolve to it.
          </p>
        )}
        <Accordion
          type="single"
          collapsible
          value={expanded}
          onValueChange={setExpanded}
          className="name-groups"
        >
          {active.map((bucket) => (
            <GenreRow
              key={bucket.id}
              bucket={bucket}
              data={data}
              busy={busy}
              change={change}
              error={error}
            />
          ))}
        </Accordion>
      </section>
      {error && <Failure error={error} />}
    </div>
  );
}

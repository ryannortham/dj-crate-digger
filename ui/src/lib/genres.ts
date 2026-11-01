import { api, ApiError, json, queryClient } from "@/lib/api";
import { validateName } from "@/lib/name-validation";

export interface Bucket {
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
}
export interface Catalogue {
  buckets: Bucket[];
  concepts: Concept[];
  aliases: { alias_key: string; scope: string; concept_id: number }[];
  parents: { child_id: number; parent_id: number }[];
}
export type GenreResource = "bucket" | "group" | "alias";
export interface GenreValues {
  id?: number;
  name?: string;
  state?: string;
  bucket_id?: number;
  concept_id?: number;
  scope?: string;
}
interface Edit {
  resource: GenreResource;
  values: GenreValues;
  remove: boolean;
  bucketId: number;
  conceptId: number;
  after?: Promise<boolean>;
  resolve: () => void;
  reject: (error: unknown) => void;
}

const key = (name: string) =>
  name.normalize("NFKC").trim().replace(/\s+/g, " ").toLocaleLowerCase();
const edits: Edit[] = [];
const bucketIds = new Map<number, number>();
const conceptIds = new Map<number, number>();
let nextId = -1;
let confirmed: Catalogue;
let running = false;
let revision = 0;

const bucketId = (id: number) => bucketIds.get(id) ?? id;
const conceptId = (id: number) => conceptIds.get(id) ?? id;
export function genreKey(id: number) {
  for (const [temporary, actual] of bucketIds)
    if (actual === id) return temporary;
  return id;
}

function getConcept(data: Catalogue, edit: Edit, name: string) {
  let item = data.concepts.find((c) => key(c.name) === key(name));
  if (!item) {
    item = {
      id: conceptId(edit.conceptId),
      name,
      bucket_id: null,
      excluded: false,
    };
    data.concepts.push(item);
  }
  return item;
}

function apply(data: Catalogue, edit: Edit) {
  const { resource, values: v, remove } = edit;
  if (resource === "bucket") {
    let bucket = data.buckets.find((b) =>
      v.id != null ? b.id === bucketId(v.id) : key(b.name) === key(v.name!),
    );
    if (!bucket) {
      if (remove || v.id != null) return;
      bucket = {
        id: bucketId(edit.bucketId),
        name: v.name!,
        state: "active",
        kind: "musical",
        tracks: 0,
      };
      data.buckets.push(bucket);
    }
    if (v.name != null) bucket.name = v.name;
    bucket.state = remove ? "retired" : (v.state ?? "active");
    if (!remove) getConcept(data, edit, bucket.name).bucket_id = bucket.id;
  } else if (resource === "group") {
    applyGroup(data, edit);
  } else {
    data.aliases = data.aliases.filter(
      (a) =>
        !(key(a.alias_key) === key(v.name!) && a.scope === (v.scope ?? "")),
    );
    if (!remove)
      data.aliases.push({
        alias_key: key(v.name!),
        scope: v.scope ?? "",
        concept_id: conceptId(v.concept_id!),
      });
  }
}

function applyGroup(data: Catalogue, edit: Edit) {
  const { values: v, remove } = edit;

  const alias = data.aliases.find(
    (a) => !a.scope && key(a.alias_key) === key(v.name ?? ""),
  );
  const member =
    v.concept_id != null
      ? data.concepts.find((c) => c.id === conceptId(v.concept_id!))
      : alias
        ? data.concepts.find((c) => c.id === alias.concept_id)
        : getConcept(data, edit, v.name!);
  if (!member) return;
  if (remove) {
    member.bucket_id = null;
    return;
  }
  const target = data.buckets.find((b) => b.id === bucketId(v.bucket_id!));
  if (!target) return;
  const source = data.buckets.find(
    (b) => b.state === "active" && key(b.name) === key(member.name),
  );
  if (source && source.id !== target.id) {
    source.state = "retired";
    target.tracks += source.tracks;
    for (const c of data.concepts)
      if (c.bucket_id === source.id) c.bucket_id = target.id;
  } else member.bucket_id = target.id;
}

function projected() {
  const data = structuredClone(confirmed);
  for (const edit of edits) apply(data, edit);
  return data;
}
function publish() {
  queryClient.setQueryData(["genres"], projected());
}

export async function loadGenres(signal: AbortSignal): Promise<Catalogue> {
  if (edits.length) return projected();
  const started = revision;
  const data = await api<Catalogue>("/api/genres?details=false", { signal });
  if (started !== revision)
    return queryClient.getQueryData<Catalogue>(["genres"])!;
  confirmed = data;
  return data;
}

export function editGenres(
  resource: GenreResource,
  values: GenreValues,
  remove = false,
  after?: Promise<boolean>,
): Promise<void> {
  if (values.name != null)
    values = { ...values, name: validateName(values.name, 120, "Genre name") };
  if (!edits.length)
    confirmed = queryClient.getQueryData<Catalogue>(["genres"])!;
  revision++;
  void queryClient.cancelQueries({ queryKey: ["genres"] });
  const promise = new Promise<void>((resolve, reject) => {
    edits.push({
      resource,
      values,
      remove,
      after,
      bucketId: nextId--,
      conceptId: nextId--,
      resolve,
      reject,
    });
  });
  publish();
  void drain();
  return promise;
}

async function drain() {
  if (running) return;
  running = true;
  while (edits.length) {
    const edit = edits[0];
    try {
      if (!edit.after || (await edit.after)) await save(edit);
      edits.shift();
      publish();
      edit.resolve();
    } catch (error) {
      edits.shift();
      publish();
      edit.reject(error);
    }
  }
  running = false;
  void queryClient.invalidateQueries({ queryKey: ["track"] });
}

async function save(edit: Edit) {
  const values = { ...edit.values };
  for (const field of ["id", "bucket_id", "concept_id"] as const) {
    const id = values[field];
    if (id == null) continue;
    values[field] = field === "concept_id" ? conceptId(id) : bucketId(id);
    if (values[field] < 0)
      throw new Error("The genre this change depends on could not be saved.");
  }
  const previous = confirmed;
  for (;;) {
    try {
      confirmed = await api<Catalogue>(
        "/api/genres?details=false",
        json(edit.remove ? "DELETE" : "PATCH", {
          resource: edit.resource,
          values,
        }),
      );
      break;
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 409) throw error;
      // Keep the optimistic draft queued while background enrichment owns the runner.
      await new Promise((resolve) => setTimeout(resolve, 1200));
    }
  }
  if (values.name != null) {
    const bucket = confirmed.buckets.find(
      (b) => key(b.name) === key(values.name!),
    );
    const concept = confirmed.concepts.find(
      (c) => key(c.name) === key(values.name!),
    );
    if (
      bucket &&
      edit.resource === "bucket" &&
      values.id == null &&
      !previous.buckets.some((b) => key(b.name) === key(values.name!))
    )
      bucketIds.set(edit.bucketId, bucket.id);
    if (
      concept &&
      !previous.concepts.some((c) => key(c.name) === key(values.name!))
    )
      conceptIds.set(edit.conceptId, concept.id);
  }
}

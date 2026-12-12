import { api, json, queryClient } from "@/lib/api";
import { writeWhenRunnerAvailable } from "./runner-wait";
import { serialise } from "@/lib/autosave";
import { validateName } from "@/lib/name-validation";

export interface NameRule {
  name: string;
  variants: string[];
}
export interface NamesData {
  items: NameRule[];
  track_counts?: Record<string, number>;
  people: { name: string }[];
}
interface Edit {
  rule: NameRule;
  remove: boolean;
  variant?: string;
}
const same = (a: string, b: string) =>
  a.toLocaleLowerCase() === b.toLocaleLowerCase();
const edits: Edit[] = [];
let confirmed: NamesData;
let revision = 0;

function apply(data: NamesData, { rule, remove, variant }: Edit): NamesData {
  const previous = data.items.find((item) => same(item.name, rule.name));
  const items = data.items.filter((item) => !same(item.name, rule.name));
  if (remove) {
    if (variant && previous)
      items.push({
        ...previous,
        variants: previous.variants.filter((name) => !same(name, variant)),
      });
  } else {
    const variants = [...(previous?.variants ?? [])];
    for (const name of rule.variants)
      if (!variants.some((value) => same(value, name))) variants.push(name);
    items.push({ ...rule, variants });
  }
  return { ...data, items };
}
function projected() {
  return edits.reduce(apply, confirmed);
}
function publish() {
  queryClient.setQueryData(["names"], projected());
}
export async function loadNames(signal: AbortSignal): Promise<NamesData> {
  if (edits.length) return projected();
  const started = revision;
  const data = await api<NamesData>("/api/names", { signal });
  if (started !== revision)
    return queryClient.getQueryData<NamesData>(["names"])!;
  confirmed = data;
  return data;
}
export function editNames(
  rule: NameRule,
  remove = false,
  variant?: string,
  after?: Promise<boolean>,
): Promise<void> {
  rule = {
    name: validateName(rule.name, 200, "Artist name"),
    variants: rule.variants.map((name) =>
      validateName(name, 200, "Artist variant"),
    ),
  };
  if (variant !== undefined)
    variant = validateName(variant, 200, "Artist variant");
  if (!edits.length)
    confirmed = queryClient.getQueryData<NamesData>(["names"])!;
  revision++;
  void queryClient.cancelQueries({ queryKey: ["names"] });
  const edit = { rule, remove, variant };
  edits.push(edit);
  publish();
  return serialise(async () => {
    try {
      if (after && !(await after)) return;
      if (remove)
        await writeWhenRunnerAvailable(
          `/api/names?${new URLSearchParams({ name: rule.name, dry_run: "false", ...(variant ? { variant } : {}) })}`,
          { method: "DELETE" },
        );
      else
        await writeWhenRunnerAvailable(
          "/api/names",
          json("PUT", { ...rule, dry_run: false }),
        );
      confirmed = apply(confirmed, edit);
    } finally {
      edits.splice(edits.indexOf(edit), 1);
      publish();
      if (!edits.length) void queryClient.invalidateQueries();
    }
  });
}

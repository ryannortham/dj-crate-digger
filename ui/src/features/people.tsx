import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, json, queryClient } from "@/lib/api";
import { dateLabel, labels, safeUrl } from "@/lib/format";
import type {
  Page,
  Person,
  PersonProfile,
  Preference,
  Role,
} from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import {
  Choice,
  ExternalLink,
  Failure,
  Field,
  Loading,
} from "@/components/shared";
import { Cover, Portrait } from "@/components/artwork";
import { useRuns } from "./runs";

export const preferenceLevels = [
  ["block", "Block"],
  ["less", "Less"],
  ["", "Normal"],
  ["more", "More"],
  ["favourite", "Favourite"],
] as const;
export function preferenceRequest(
  name: string,
  role: Role,
  value: string,
): [string, RequestInit] {
  if (!preferenceLevels.some(([key]) => key === value))
    throw new Error("Choose a valid preference.");
  return value
    ? ["/api/prefs", json("PUT", { name, role, preference: value })]
    : [
        `/api/prefs?${new URLSearchParams({ name, role })}`,
        { method: "DELETE" },
      ];
}
function PreferenceControl({
  name,
  role,
  initial,
  scope,
  onSaved,
}: {
  name: string;
  role: Role;
  initial?: string | null;
  scope?: string;
  onSaved?: () => void;
}) {
  const [value, setValue] = useState(initial || ""),
    [busy, setBusy] = useState(false),
    [uncertain, setUncertain] = useState(false),
    [legacy, setLegacy] = useState(scope === "all_credits");
  const saved = useQuery({
    queryKey: ["prefs"],
    queryFn: () => api<Preference[]>("/api/prefs"),
    enabled: initial === undefined,
    staleTime: 0,
  });
  const current =
    initial === undefined
      ? saved.data?.find((item) => item.name === name && item.role === role)
          ?.preference || ""
      : value;
  async function change(next: string) {
    setBusy(true);
    setValue(next);
    try {
      await api(...preferenceRequest(name, role, next));
      setLegacy(false);
      await queryClient.invalidateQueries({ queryKey: ["prefs"] });
      void queryClient.invalidateQueries({ queryKey: ["people"] });
      toast.success(
        `${name}: ${role === "dj" ? "DJ" : role} preference saved.`,
      );
      onSaved?.();
    } catch (error) {
      try {
        const rows = await api<Preference[]>("/api/prefs");
        setValue(
          rows.find((item) => item.name === name && item.role === role)
            ?.preference || "",
        );
        queryClient.setQueryData(["prefs"], rows);
      } catch {
        setUncertain(true);
      }
      toast.error((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Choice
      label={`${name}: ${role === "dj" ? "DJ" : role} preference`}
      value={current}
      options={preferenceLevels}
      disabled={busy || uncertain || (initial === undefined && saved.isPending)}
      title={
        legacy
          ? "Legacy preference applies to all production credits. Changing it scopes it to original productions."
          : undefined
      }
      onChange={(next) => void change(next)}
    />
  );
}
export function PreferenceDialog({ name, role }: { name: string; role: Role }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button
          variant="link"
          className="h-auto p-0 text-foreground"
          aria-label={`Adjust ${name}: ${role === "dj" ? "DJ" : role} preference`}
        >
          {name}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{name}</DialogTitle>
          <DialogDescription>
            {role === "dj" ? "DJ" : role} preference. Changes apply only to this
            role.
          </DialogDescription>
        </DialogHeader>
        <PreferenceControl
          name={name}
          role={role}
          onSaved={() => setOpen(false)}
        />
      </DialogContent>
    </Dialog>
  );
}
function evidence(person: Person | PersonProfile) {
  const sets =
    typeof person.tracklists === "number"
      ? person.tracklists
      : person.tracklists?.total || 0;
  return person.role === "dj"
    ? `${person.collection_tracks || 0} collection tracks${person.owned_productions ? ` · ${person.owned_productions} original productions` : ""}${person.owned_remixes ? ` · ${person.owned_remixes} remixes / edits` : ""} · ${sets ? `${sets} known sets · ${person.liked_tracks || 0} liked tracks in their sets` : "No sets fetched yet"}`
    : `${person.liked_tracks || 0} liked tracks · ${person.owned_tracks || 0} in your collection · ${sets} tracklists`;
}
function Paging({
  offset,
  total,
  limit,
  onChange,
}: {
  offset: number;
  total: number;
  limit: number;
  onChange: (offset: number) => void;
}) {
  return (
    <div className="paging flex items-center gap-4 py-5">
      <Button
        variant="outline"
        onClick={() => onChange(Math.max(0, offset - limit))}
        disabled={!offset}
      >
        Previous
      </Button>
      <span className="text-sm text-muted-foreground">
        {total
          ? `${offset + 1}–${Math.min(offset + limit, total)} of ${total}`
          : "No results"}
      </span>
      <Button
        variant="outline"
        disabled={offset + limit >= total}
        onClick={() => onChange(offset + limit)}
      >
        Next
      </Button>
    </div>
  );
}
function Profile({
  id,
  role,
  onBack,
  onDig,
}: {
  id: number;
  role: Role;
  onBack: () => void;
  onDig: (names: string[]) => void;
}) {
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: ["people", id, role, offset],
    queryFn: () =>
      api<PersonProfile>(
        `/api/people/${id}?${new URLSearchParams({ role, limit: "20", offset: String(offset) })}`,
      ),
  });
  if (query.isPending) return <Loading />;
  if (query.error)
    return <Failure error={query.error} retry={() => void query.refetch()} />;
  const person = query.data;
  return (
    <div className="space-y-6">
      <Button variant="ghost" onClick={onBack}>
        Back to people
      </Button>
      <section className="person-profile flex flex-wrap items-center gap-5 rounded-xl border bg-card p-6">
        <Portrait person={person} className="hero-portrait" />
        <div className="min-w-0 flex-1">
          <h2>{person.name}</h2>
          <p className="mt-2 text-sm text-muted-foreground">
            {evidence(person)}
          </p>
        </div>
        <div className="space-y-2">
          <PreferenceControl
            name={person.name}
            role={role}
            initial={person.preference || ""}
            scope={person.preference_scope}
          />
          {role === "dj" && (
            <Button
              variant="outline"
              aria-label={`Plan a dig with ${person.name}`}
              onClick={() => onDig([person.name])}
            >
              Plan a dig
            </Button>
          )}
        </div>
        <p className="basis-full text-sm text-muted-foreground">
          {role === "dj" ? "DJ" : "Producer"} preferences apply only to this
          role.
        </p>
      </section>
      <section>
        <h3>Recent tracklists</h3>
        {!person.tracklists.items.length && <p>No tracklists on this page.</p>}
        {person.tracklists.items.map((item, i) => (
          <article key={i} className="flex justify-between gap-4 border-b py-4">
            <div>
              <strong>{item.title}</strong>
              <p className="text-sm text-muted-foreground">
                {[
                  item.curators?.join(", "),
                  item.event,
                  dateLabel(item.recorded_at),
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
            {safeUrl(item.url) && (
              <ExternalLink href={item.url}>Open tracklist</ExternalLink>
            )}
          </article>
        ))}
      </section>
      <section>
        <h3>Tracks you reviewed</h3>
        {!person.reviews.items.length && <p>No reviews on this page.</p>}
        {person.reviews.items.map((item) => (
          <article
            key={item.track_id}
            className="flex items-center gap-4 border-b py-4"
          >
            <Cover track={item} />
            <strong>
              {item.artist} — {item.title}
            </strong>
            <span className="text-sm text-muted-foreground">
              {item.verdict && labels[item.verdict]} ·{" "}
              {dateLabel(item.reviewed_at)}
            </span>
          </article>
        ))}
      </section>
      <Paging
        offset={offset}
        total={Math.max(person.tracklists.total, person.reviews.total)}
        limit={20}
        onChange={setOffset}
      />
    </div>
  );
}
export function addParams(url: string, text: string, title: string) {
  url = url.trim();
  text = text.trim();
  title = title.trim();
  if (Boolean(url) === Boolean(text))
    throw new Error("Enter a tracklist link or pasted tracks, not both.");
  if (url && !safeUrl(url))
    throw new Error("Enter a full HTTPS tracklist link.");
  return url ? { url } : { text, ...(title ? { title } : {}) };
}
function AddTracklist() {
  const { start, busy } = useRuns();
  const [url, setUrl] = useState(""),
    [text, setText] = useState(""),
    [title, setTitle] = useState(""),
    [message, setMessage] = useState("");
  return (
    <Accordion type="single" collapsible>
      <AccordionItem value="add">
        <AccordionTrigger>Add a tracklist</AccordionTrigger>
        <AccordionContent>
          <form
            className="max-w-xl space-y-4"
            onSubmit={async (event) => {
              event.preventDefault();
              try {
                const run = await start(
                  "tracklists-add",
                  addParams(url, text, title),
                );
                setMessage(
                  run?.status === "done"
                    ? "Tracklist added. New finds are available in the queue."
                    : "Check Activity for the outcome and next steps.",
                );
              } catch (error) {
                setMessage((error as Error).message);
              }
            }}
          >
            <Field id="tracklist-url" label="Tracklist link">
              <Input
                id="tracklist-url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://…"
              />
            </Field>
            <p className="text-sm text-muted-foreground">
              Or paste one track per line:
            </p>
            <Field id="tracklist-text" label="Tracks">
              <Textarea
                id="tracklist-text"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={"Artist - Title\nArtist - Title"}
              />
            </Field>
            <Field
              id="tracklist-title"
              label="Title for pasted tracks (optional)"
            >
              <Input
                id="tracklist-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </Field>
            <Button type="submit" disabled={busy}>
              Add tracklist
            </Button>
            <p role="status">{message}</p>
          </form>
        </AccordionContent>
      </AccordionItem>
    </Accordion>
  );
}
export function People({
  personId,
  onProfile,
  onDig,
}: {
  personId?: number;
  onProfile: (id?: number) => void;
  onDig: (names?: string[]) => void;
}) {
  const [role, setRole] = useState<Role>("dj"),
    [search, setSearch] = useState(""),
    [name, setName] = useState(""),
    [preference, setPreference] = useState(""),
    [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: ["people", role, search, preference, offset],
    queryFn: () =>
      api<Page<Person>>(
        `/api/people?${new URLSearchParams({ role, search, ...(preference ? { preference } : {}), offset: String(offset), limit: "30" })}`,
      ),
    enabled: !personId,
  });
  if (personId)
    return (
      <Profile
        key={`${personId}:${role}`}
        id={personId}
        role={role}
        onBack={() => onProfile()}
        onDig={onDig}
      />
    );
  return (
    <div className="space-y-6">
      <form
        className="directory-toolbar grid gap-4 sm:grid-cols-[1fr_1fr_2fr_auto]"
        onSubmit={(e) => {
          e.preventDefault();
          setSearch(name.trim());
          setOffset(0);
        }}
      >
        <Field id="people-role" label="Role">
          <Choice
            id="people-role"
            label="Role"
            value={role}
            options={[
              ["dj", "People to search"],
              ["producer", "Original producers"],
              ["remixer", "Remixers / editors"],
            ]}
            onChange={(value) => {
              setRole(value as Role);
              setOffset(0);
            }}
          />
        </Field>
        <Field id="people-preference" label="Preference">
          <Choice
            id="people-preference"
            label="Preference"
            value={preference}
            options={[
              ["", "All preferences"],
              ...preferenceLevels.filter(([key]) => key),
            ]}
            onChange={(value) => {
              setPreference(value);
              setOffset(0);
            }}
          />
        </Field>
        <Field id="people-name" label="Name">
          <Input
            id="people-name"
            type="search"
            placeholder="Find a person"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Button type="submit" className="self-end">
          Find
        </Button>
      </form>
      <div className="flex gap-3">
        <Button
          variant="ghost"
          onClick={() => {
            setName("");
            setSearch("");
            setPreference("");
            setOffset(0);
          }}
        >
          Clear filters
        </Button>
        <Button variant="outline" onClick={() => onDig()}>
          Plan next dig
        </Button>
      </div>
      <AddTracklist />
      <p className="text-sm text-muted-foreground">
        Everyone credited in your collection, plus people from known sets and
        your preferences. Ordered by liked tracks, collection credits and known
        sets.
      </p>
      {query.isPending ? (
        <Loading />
      ) : query.error ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        <>
          {!query.data.items.length && (
            <p>
              No people match these filters. Try another name or preference.
            </p>
          )}
          {query.data.items.map((person) => (
            <article
              key={person.person_id || person.name}
              className="person-row"
            >
              <Portrait person={person} />
              <div className="min-w-0">
                <Button
                  variant="link"
                  className="h-auto justify-start p-0 text-left text-base text-foreground"
                  onClick={() => onProfile(person.person_id)}
                >
                  {person.name}
                </Button>
                <p className="mt-1 text-sm text-muted-foreground">
                  {evidence({ ...person, role })}
                </p>
                {person.search_waits?.map((wait) => (
                  <p
                    key={wait.source}
                    className="text-xs text-muted-foreground"
                  >
                    {wait.source}: next automatic search after{" "}
                    {new Date(wait.until).toLocaleString("en-GB")}
                  </p>
                ))}
              </div>
              <PreferenceControl
                key={`${person.name}:${role}:${person.preference}`}
                name={person.name}
                role={role}
                initial={person.preference || ""}
                scope={person.preference_scope}
              />
              {role === "dj" && (
                <Button
                  variant="outline"
                  aria-label={`Plan a dig with ${person.name}`}
                  onClick={() => onDig([person.name])}
                >
                  Plan a dig
                </Button>
              )}
            </article>
          ))}
          <Paging
            offset={offset}
            total={query.data.total}
            limit={query.data.limit || 30}
            onChange={setOffset}
          />
        </>
      )}
    </div>
  );
}

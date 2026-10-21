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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Choice, ExternalLink, Failure, Loading } from "@/components/shared";
import { Cover, Portrait } from "@/components/artwork";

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
      help={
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
export function People({
  personId,
  onProfile,
  onDig,
}: {
  personId?: number;
  onProfile: (id?: number) => void;
  onDig: (names?: string[]) => void;
}) {
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: ["people", "dj", offset],
    queryFn: () =>
      api<Page<Person>>(
        `/api/people?${new URLSearchParams({ role: "dj", offset: String(offset), limit: "30" })}`,
      ),
    enabled: !personId,
  });
  if (personId)
    return (
      <Profile
        key={personId}
        id={personId}
        role="dj"
        onBack={() => onProfile()}
        onDig={onDig}
      />
    );
  return (
    <div className="space-y-6">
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
            <p>No people yet. Sync your collection to get started.</p>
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
                  {evidence({ ...person, role: "dj" })}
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
                key={`${person.name}:${person.preference}`}
                name={person.name}
                role="dj"
                initial={person.preference || ""}
                scope={person.preference_scope}
              />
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

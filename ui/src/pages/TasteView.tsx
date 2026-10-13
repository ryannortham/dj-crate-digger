import React, { useEffect, useRef, useState } from "react";
import { Check, Loader2, Plus, Search, UserRound } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  PageHeader,
  PageHeaderDescription,
  PageHeaderTitle,
} from "@/components/ui/page-header";
import { Slider } from "@/components/ui/slider";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { apiUrl } from "@/lib/api";

type Role = "producer" | "selector";
type Preference = "block" | "less" | "more" | "favorite";
type PreferenceChoice = Preference | "default";
type EvidenceState = "uncalibrated" | "promising" | "proven" | "trusted";
type Profile = {
  familiarity: number;
  selector_trust: number;
  exposure: number;
  freshness: number;
};
type Entity = {
  id: number;
  name: string;
  image_url: string | null;
  preference: PreferenceChoice;
  state: EvidenceState;
  score: number;
  explanation: string;
  components: Record<string, unknown>;
  provenance: {
    evidence_count: number;
    sources: {
      parser_method: string;
      parser_version: string;
      verification_status: string;
      count: number;
    }[];
  };
  lifecycle: {
    status: string;
    source: string;
    first_seen_at: string | null;
    last_seen_at: string | null;
  };
};
type EntityPage = {
  entities: Entity[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
};
type PlanSource = {
  name: string;
  role: string;
  kind: "primary" | "backfill";
  evidence_kind: "proven" | "exploration";
  evidence_state: string;
  score: number;
  reason: string;
};
type Preview = {
  persisted: false;
  effects: {
    max_tracklist_age_days: number;
    exposure_preference: { posture: string; instruction: string };
    source_allocation: {
      unfamiliar_producer_share: number;
      exploratory_selector_share: number;
    };
  };
  primary_sources: PlanSource[];
  backfill_sources: PlanSource[];
  proven_anchors: number;
  exploration_anchors: number;
  cooled_down_sources: number;
};

const stops = [0, 25, 50, 75, 100];
const pageSize = 30;
const preferenceChoices: PreferenceChoice[] = [
  "block",
  "less",
  "default",
  "more",
  "favorite",
];
const controls: {
  key: keyof Profile;
  title: string;
  low: string;
  high: string;
  labels: string[];
}[] = [
  {
    key: "familiarity",
    title: "Producers",
    low: "More new",
    high: "More familiar",
    labels: [
      "Much more new",
      "More new",
      "Balanced",
      "More familiar",
      "Much more familiar",
    ],
  },
  {
    key: "selector_trust",
    title: "Selectors",
    low: "More new",
    high: "More proven",
    labels: [
      "Much more new",
      "More new",
      "Balanced",
      "More proven",
      "Only proven",
    ],
  },
  {
    key: "exposure",
    title: "Tracks",
    low: "Include popular",
    high: "Avoid popular",
    labels: [
      "Include popular",
      "Lean current",
      "Balanced",
      "Lean rare",
      "Avoid popular",
    ],
  },
  {
    key: "freshness",
    title: "How recent",
    low: "Newest",
    high: "Further back",
    labels: [
      "Last month",
      "Last 2 months",
      "Last 3 months",
      "Last 4 months",
      "Last 6 months",
    ],
  },
];

function ProfileControl({
  control,
  value,
  onChange,
}: {
  control: (typeof controls)[number];
  value: number;
  onChange: (value: number) => void;
}) {
  const index = stops.indexOf(value);
  return (
    <div className="border-b border-border/50 py-5 last:border-0">
      <div className="mb-3 flex items-baseline justify-between gap-4">
        <p className="font-medium">{control.title}</p>
        <p className="text-sm text-primary">{control.labels[index]}</p>
      </div>
      <Slider
        min={0}
        max={4}
        step={1}
        value={[index]}
        aria-label={control.title}
        aria-valuetext={control.labels[index]}
        onValueChange={([next]) => onChange(stops[next])}
      />
      <div className="mt-2 flex justify-between text-xs text-muted-foreground">
        <span>{control.low}</span>
        <span>{control.high}</span>
      </div>
    </div>
  );
}

function EntityList({
  role,
  refreshVersion,
  onChanged,
}: {
  role: Role;
  refreshVersion: number;
  onChanged: () => void;
}) {
  const [page, setPage] = useState<EntityPage | null>(null);
  const [query, setQuery] = useState("");
  const [state, setState] = useState("");
  const [preference, setPreferenceFilter] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [newName, setNewName] = useState("");
  const [busy, setBusy] = useState<number | "new" | "more" | null>(null);
  const [error, setError] = useState("");
  const requestVersion = useRef(0);

  const load = async (offset = 0, append = false) => {
    const request = ++requestVersion.current;
    if (!append) setPage(null);
    setError("");
    const params = new URLSearchParams({
      role,
      query,
      limit: String(pageSize),
      offset: String(offset),
    });
    if (state) params.append("state", state);
    if (preference) params.append("preference", preference);
    if (roleFilter)
      params.set(
        role === "producer" ? "in_recent_window" : "anchor_eligible",
        roleFilter,
      );
    try {
      const response = await fetch(apiUrl(`/api/v1/entities?${params}`));
      if (!response.ok) throw new Error("Could not load this role list.");
      const result = (await response.json()) as EntityPage;
      if (request !== requestVersion.current) return;
      setPage((current) =>
        append && current
          ? { ...result, entities: [...current.entities, ...result.entities] }
          : result,
      );
    } catch (reason) {
      if (request === requestVersion.current)
        setError(
          reason instanceof Error
            ? reason.message
            : "Could not load this role list.",
        );
    }
  };

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void load();
    }, 200);
    return () => window.clearTimeout(timer);
    // The request version prevents stale search and filter responses from replacing newer results.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [role, query, state, preference, roleFilter, refreshVersion]);

  const savePreference = async (entity: Entity, next: PreferenceChoice) => {
    setBusy(entity.id);
    setError("");
    const url = `/api/v1/entities/${entity.id}/roles/${role}/preference`;
    try {
      const response = await fetch(
        apiUrl(url),
        next === "default"
          ? { method: "DELETE" }
          : {
              method: "PUT",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ preference: next }),
            },
      );
      if (!response.ok) throw new Error("Could not save the preference.");
      await load();
      onChanged();
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not save the preference.",
      );
    } finally {
      setBusy(null);
    }
  };

  const add = async () => {
    if (!newName.trim()) return;
    setBusy("new");
    setError("");
    try {
      const response = await fetch(apiUrl("/api/v1/entities"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: newName, roles: [role] }),
      });
      if (!response.ok) throw new Error("Could not add the entity.");
      setNewName("");
      await load();
      onChanged();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Could not add the entity.",
      );
    } finally {
      setBusy(null);
    }
  };

  const title = role === "producer" ? "Producers" : "Selectors";
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>
          Independent role preferences. The default list includes every active
          normalized {role}; use filters to inspect its evidence state.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input
            value={newName}
            onChange={(event) => setNewName(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void add()}
            placeholder={`Add a ${role}...`}
          />
          <Button onClick={() => void add()} disabled={busy === "new"}>
            {busy === "new" ? (
              <Loader2 className="mr-1 h-4 w-4 animate-spin" />
            ) : (
              <Plus className="mr-1 h-4 w-4" />
            )}{" "}
            Add
          </Button>
        </div>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative sm:col-span-2 lg:col-span-1">
            <Search className="absolute left-3 top-3 h-4 w-4 text-muted-foreground" />
            <Input
              className="pl-9"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={`Search ${title.toLowerCase()}...`}
            />
          </div>
          <select
            aria-label="Evidence state"
            className="h-10 rounded-md border border-input bg-background px-3 text-sm"
            value={state}
            onChange={(event) => setState(event.target.value)}
          >
            <option value="">All evidence states</option>
            <option value="trusted">Trusted</option>
            <option value="proven">Proven</option>
            <option value="promising">Promising</option>
            <option value="uncalibrated">Uncalibrated</option>
          </select>
          <select
            aria-label="Preference"
            className="h-10 rounded-md border border-input bg-background px-3 text-sm"
            value={preference}
            onChange={(event) => setPreferenceFilter(event.target.value)}
          >
            <option value="">All preferences</option>
            {preferenceChoices.map((choice) => (
              <option key={choice} value={choice}>
                {choice[0].toUpperCase() + choice.slice(1)}
              </option>
            ))}
          </select>
          <select
            aria-label={
              role === "producer" ? "Collection window" : "Dig eligibility"
            }
            className="h-10 rounded-md border border-input bg-background px-3 text-sm"
            value={roleFilter}
            onChange={(event) => setRoleFilter(event.target.value)}
          >
            <option value="">
              {role === "producer"
                ? "Any collection window"
                : "Any dig eligibility"}
            </option>
            <option value="true">
              {role === "producer"
                ? "Recent collection evidence"
                : "Eligible for a dig"}
            </option>
            <option value="false">
              {role === "producer"
                ? "Outside recent window"
                : "Not dig eligible"}
            </option>
          </select>
        </div>
        {error && (
          <div className="rounded-md bg-destructive/10 p-3 text-sm text-destructive">
            {error}{" "}
            <button className="underline" onClick={() => void load()}>
              Retry
            </button>
          </div>
        )}
        {!page && !error && (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading{" "}
            {title.toLowerCase()}...
          </div>
        )}
        {page && (
          <>
            <div className="flex items-center justify-between text-sm text-muted-foreground">
              <span>
                {page.total} {page.total === 1 ? role : `${role}s`}
              </span>
              <span>Showing {page.entities.length}</span>
            </div>
            {page.entities.length === 0 ? (
              <div className="py-12 text-center text-sm text-muted-foreground">
                No {title.toLowerCase()} match these filters.
              </div>
            ) : (
              <div className="divide-y divide-border/50">
                {page.entities.map((entity) => (
                  <div key={entity.id} className="space-y-3 py-5">
                    <div className="flex min-w-0 items-center gap-3">
                      {entity.image_url ? (
                        <img
                          className="h-10 w-10 rounded-full object-cover"
                          src={entity.image_url}
                          alt=""
                        />
                      ) : (
                        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-muted">
                          <UserRound className="h-5 w-5 text-muted-foreground" />
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="truncate font-medium">{entity.name}</p>
                          <Badge variant="secondary">{entity.state}</Badge>
                          <span className="text-xs tabular-nums text-muted-foreground">
                            {Math.round(entity.score)} score
                          </span>
                        </div>
                        <p className="mt-1 text-sm text-muted-foreground">
                          {entity.explanation}
                        </p>
                      </div>
                    </div>
                    <div
                      className="flex flex-wrap gap-1"
                      role="group"
                      aria-label={`How often to use ${entity.name} as a ${role}`}
                    >
                      {preferenceChoices.map((choice) => {
                        const selected = entity.preference === choice;
                        return (
                          <Button
                            key={choice}
                            type="button"
                            size="sm"
                            variant={selected ? "default" : "outline"}
                            disabled={busy === entity.id}
                            onClick={() => void savePreference(entity, choice)}
                          >
                            {busy === entity.id && selected && (
                              <Loader2 className="mr-1 h-3 w-3 animate-spin" />
                            )}
                            {choice[0].toUpperCase() + choice.slice(1)}
                          </Button>
                        );
                      })}
                    </div>
                    <details className="text-xs text-muted-foreground">
                      <summary className="cursor-pointer font-medium">
                        Evidence and provenance
                      </summary>
                      <div className="mt-2 grid gap-2 rounded-md bg-muted/30 p-3 sm:grid-cols-2">
                        <p>
                          {entity.provenance.evidence_count} normalized evidence
                          records from {entity.provenance.sources.length}{" "}
                          parser/status groups.
                        </p>
                        <p>
                          Lifecycle: {entity.lifecycle.status}; first seen{" "}
                          {entity.lifecycle.first_seen_at?.slice(0, 10) ??
                            "unknown"}
                          ; last seen{" "}
                          {entity.lifecycle.last_seen_at?.slice(0, 10) ??
                            "unknown"}
                          .
                        </p>
                        <p className="sm:col-span-2">
                          Components:{" "}
                          {Object.entries(entity.components)
                            .map(
                              ([key, value]) =>
                                `${key.replace(/_/g, " ")} ${typeof value === "number" ? Math.round(value * 100) / 100 : String(value)}`,
                            )
                            .join("; ") || "No projected components."}
                        </p>
                        <p className="sm:col-span-2">
                          Provenance:{" "}
                          {entity.provenance.sources
                            .map(
                              (source) =>
                                `${source.parser_method} v${source.parser_version}, ${source.verification_status} (${source.count})`,
                            )
                            .join("; ") || "No normalized records."}
                        </p>
                      </div>
                    </details>
                  </div>
                ))}
              </div>
            )}
            {page.has_more && (
              <Button
                className="w-full"
                variant="outline"
                disabled={busy === "more"}
                onClick={async () => {
                  setBusy("more");
                  await load(page.entities.length, true);
                  setBusy(null);
                }}
              >
                {busy === "more" && (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                )}
                Load more
              </Button>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function PlanList({
  title,
  sources,
}: {
  title: string;
  sources: PlanSource[];
}) {
  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {title}
        </p>
        <span className="text-xs tabular-nums text-muted-foreground">
          {sources.length}
        </span>
      </div>
      {sources.length === 0 ? (
        <p className="rounded-md bg-background/60 p-3 text-sm text-muted-foreground">
          No {title.toLowerCase()}.
        </p>
      ) : (
        <div className="space-y-2">
          {sources.map((source, index) => (
            <div
              key={`${source.role}:${source.name}:${index}`}
              className="rounded-md bg-background/70 p-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{source.name}</span>
                <Badge variant="outline">{source.role}</Badge>
                <Badge variant="secondary">{source.evidence_kind}</Badge>
                <span className="ml-auto text-xs tabular-nums text-muted-foreground">
                  {Math.round(source.score)} score
                </span>
              </div>
              <p className="mt-1 text-xs text-muted-foreground">
                {source.evidence_state}:{" "}
                {source.reason || "Persisted evidence ordering"}
              </p>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function TasteView() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [status, setStatus] = useState<"saving" | "saved" | "error">("saved");
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [planRefresh, setPlanRefresh] = useState(0);
  const version = useRef(0);

  useEffect(() => {
    fetch(apiUrl("/api/v1/taste/profile"))
      .then((response) => {
        if (!response.ok) throw new Error();
        return response.json() as Promise<Profile>;
      })
      .then(setProfile)
      .catch(() => setStatus("error"));
  }, []);
  useEffect(() => {
    if (!profile) return;
    const request = ++version.current;
    const timer = window.setTimeout(async () => {
      setStatus("saving");
      try {
        const [save, next] = await Promise.all([
          fetch(apiUrl("/api/v1/taste/profile"), {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(profile),
          }),
          fetch(apiUrl("/api/v1/taste/preview"), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(profile),
          }),
        ]);
        if (!save.ok || !next.ok) throw new Error();
        const result = (await next.json()) as Preview;
        if (request === version.current) {
          setPreview(result);
          setStatus("saved");
        }
      } catch {
        if (request === version.current) setStatus("error");
      }
    }, 300);
    return () => window.clearTimeout(timer);
  }, [profile, planRefresh]);

  const update = (key: keyof Profile, value: number) =>
    setProfile((current) => (current ? { ...current, [key]: value } : current));
  const roleChanged = () => {
    setRefreshVersion((current) => current + 1);
    setPlanRefresh((current) => current + 1);
  };
  if (!profile)
    return (
      <div className="p-8 text-center text-muted-foreground">
        {status === "error"
          ? "Could not load Taste Lab."
          : "Loading Taste Lab..."}
      </div>
    );
  const statusText =
    status === "saving"
      ? "Saving and refreshing plan..."
      : status === "error"
        ? "Could not save changes"
        : "Saved";
  return (
    <div className="pb-24">
      <PageHeader>
        <div>
          <PageHeaderTitle>Taste Lab</PageHeaderTitle>
          <PageHeaderDescription>
            Shape future digs and correct individual producer or selector
            preferences.
          </PageHeaderDescription>
        </div>
        <p
          className={`text-sm ${status === "error" ? "text-destructive" : "text-muted-foreground"}`}
        >
          {status === "saved" && (
            <Check className="mr-1 inline h-4 w-4 text-primary" />
          )}
          {statusText}
        </p>
      </PageHeader>
      <div className="mx-auto max-w-6xl space-y-6 px-4 sm:px-8">
        <div className="grid gap-6 lg:grid-cols-[0.9fr_1.1fr]">
          <Card>
            <CardHeader>
              <CardTitle>Shape your next dig</CardTitle>
              <CardDescription>
                Changes autosave and refresh a read-only preview. Favorite has highest
                manual priority, more permits exploration, and less or block prevents
                automatic selection; inferred evidence remains separate.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {controls.map((control) => (
                <ProfileControl
                  key={control.key}
                  control={control}
                  value={profile[control.key]}
                  onChange={(value) => update(control.key, value)}
                />
              ))}
            </CardContent>
          </Card>
          <Card className="bg-primary/[0.03]">
            <CardHeader>
              <CardTitle>Your next-dig preview</CardTitle>
              <CardDescription>
                {preview
                  ? "Read-only preview. Opening Dig creates the immutable plan that will run."
                  : "Refreshing the read-only preview..."}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
              {preview ? (
                <>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-md bg-background/60 p-3">
                      <p className="font-semibold">
                        {preview.primary_sources.length}
                      </p>
                      <p className="text-xs text-muted-foreground">primary</p>
                    </div>
                    <div className="rounded-md bg-background/60 p-3">
                      <p className="font-semibold">
                        {preview.backfill_sources.length}
                      </p>
                      <p className="text-xs text-muted-foreground">backfill</p>
                    </div>
                    <div className="rounded-md bg-background/60 p-3">
                      <p className="font-semibold">{preview.proven_anchors}</p>
                      <p className="text-xs text-muted-foreground">proven</p>
                    </div>
                    <div className="rounded-md bg-background/60 p-3">
                      <p className="font-semibold">
                        {preview.exploration_anchors}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        exploration
                      </p>
                    </div>
                  </div>
                  <div className="rounded-md bg-background/60 p-3 text-sm">
                    <span className="font-medium capitalize">
                      {preview.effects.exposure_preference.posture} exposure
                      preference
                    </span>
                    <span className="text-muted-foreground">
                      ; {preview.effects.exposure_preference.instruction} Tracklists up
                      to {preview.effects.max_tracklist_age_days} days old.
                    </span>
                    <p className="mt-2 text-xs text-muted-foreground">
                      Target unfamiliar producers{" "}
                      {Math.round(
                        preview.effects.source_allocation
                          .unfamiliar_producer_share * 100,
                      )}
                      %; exploratory selectors{" "}
                      {Math.round(
                        preview.effects.source_allocation
                          .exploratory_selector_share * 100,
                      )}
                      %. Shortages are reported rather than changing these targets.
                    </p>
                  </div>
                  <PlanList title="Primary" sources={preview.primary_sources} />
                  <PlanList
                    title="Backfill"
                    sources={preview.backfill_sources}
                  />
                  {preview.cooled_down_sources > 0 && (
                    <p className="text-xs text-muted-foreground">
                      {preview.cooled_down_sources} recently searched sources
                      were excluded from this preview.
                    </p>
                  )}
                </>
              ) : (
                <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" /> Updating plan...
                </div>
              )}
            </CardContent>
          </Card>
        </div>
        <Tabs defaultValue="producers">
          <TabsList>
            <TabsTrigger value="producers">Producers</TabsTrigger>
            <TabsTrigger value="selectors">Selectors</TabsTrigger>
          </TabsList>
          <TabsContent value="producers" className="mt-4">
            <EntityList
              role="producer"
              refreshVersion={refreshVersion}
              onChanged={roleChanged}
            />
          </TabsContent>
          <TabsContent value="selectors" className="mt-4">
            <EntityList
              role="selector"
              refreshVersion={refreshVersion}
              onChanged={roleChanged}
            />
          </TabsContent>
        </Tabs>
      </div>
    </div>
  );
}

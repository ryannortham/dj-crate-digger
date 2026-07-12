import React, { useEffect, useRef, useState } from "react";
import { Check, Loader2, Plus, RefreshCw, Search, UserRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { PageHeader, PageHeaderDescription, PageHeaderTitle } from "@/components/ui/page-header";
import { Slider } from "@/components/ui/slider";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

type Role = "producer" | "selector";
type Preference = "block" | "less" | "more" | "favorite";
type Profile = { familiarity: number; selector_trust: number; exposure: number; freshness: number };
type Entity = { id: number; name: string; image_url: string | null; preference: Preference | null; quality: string; explanation: string; evidence_count: number };
type Preview = { effects: { max_tracklist_age_days: number; overexposed_threshold: number }; proven_anchors: number; exploration_anchors: number };

const stops = [0, 25, 50, 75, 100];
const controls: { key: keyof Profile; title: string; low: string; high: string; labels: string[] }[] = [
  { key: "familiarity", title: "Producers", low: "More new", high: "More familiar", labels: ["Much more new", "More new", "Balanced", "More familiar", "Much more familiar"] },
  { key: "selector_trust", title: "Selectors", low: "More new", high: "More proven", labels: ["Much more new", "More new", "Balanced", "More proven", "Only proven"] },
  { key: "exposure", title: "Tracks", low: "Include popular", high: "Avoid popular", labels: ["Include popular", "Lean current", "Balanced", "Lean rare", "Avoid popular"] },
  { key: "freshness", title: "How recent", low: "Newest", high: "Further back", labels: ["Last month", "Last 2 months", "Last 3 months", "Last 4 months", "Last 6 months"] },
];

function stopIndex(value: number) { return stops.indexOf(value); }

function ProfileControl({ control, value, onChange }: { control: typeof controls[number]; value: number; onChange: (value: number) => void }) {
  const index = stopIndex(value);
  return <div className="border-b border-border/50 py-5 last:border-0"><div className="mb-3 flex items-baseline justify-between gap-4"><p className="font-medium">{control.title}</p><p className="text-sm text-primary">{control.labels[index]}</p></div><Slider min={0} max={4} step={1} value={[index]} aria-label={control.title} aria-valuetext={control.labels[index]} onValueChange={([next]) => onChange(stops[next])} /><div className="mt-2 flex justify-between text-xs text-muted-foreground"><span>{control.low}</span><span>{control.high}</span></div></div>;
}

function EntityList({ role, refreshVersion, onChanged }: { role: Role; refreshVersion: number; onChanged: () => void }) {
  const [entities, setEntities] = useState<Entity[]>([]);
  const [query, setQuery] = useState("");
  const [newName, setNewName] = useState("");
  const [busy, setBusy] = useState<number | "new" | null>(null);
  const load = async (nextQuery = query) => { const response = await fetch(`/api/v1/entities?role=${role}&query=${encodeURIComponent(nextQuery)}`); if (response.ok) setEntities((await response.json() as { entities: Entity[] }).entities); };
  useEffect(() => {
    // Reloading on a changed role preference is the purpose of this effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load("");
    // `load` captures the fixed role and current query for this list instance.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshVersion]);
  const setPreference = async (entity: Entity, preference: Preference | "default") => { setBusy(entity.id); const url = `/api/v1/entities/${entity.id}/roles/${role}/preference`; await fetch(url, preference === "default" ? { method: "DELETE" } : { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ preference }) }); await load(); setBusy(null); onChanged(); };
  const add = async () => { if (!newName.trim()) return; setBusy("new"); const response = await fetch("/api/v1/entities", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: newName, roles: [role] }) }); if (response.ok) { setNewName(""); await load(); onChanged(); } setBusy(null); };
  const refresh = async (entity: Entity) => { setBusy(entity.id); await fetch(`/api/v1/entities/${entity.id}/metadata/tidal`, { method: "POST" }); await load(); setBusy(null); };
  const title = role === "producer" ? "Producers" : "Selectors";
  return <Card><CardHeader><CardTitle>{title}</CardTitle><CardDescription>Change how often each role appears in future digs. This does not affect the other role.</CardDescription></CardHeader><CardContent className="space-y-4"><div className="flex gap-2"><Input value={newName} onChange={(event) => setNewName(event.target.value)} onKeyDown={(event) => event.key === "Enter" && void add()} placeholder={`Add a ${role}...`} /><Button onClick={() => void add()} disabled={busy === "new"}><Plus className="mr-1 h-4 w-4" /> Add</Button></div><div className="relative"><Search className="absolute left-3 top-3 h-4 w-4 text-muted-foreground" /><Input className="pl-9" value={query} onChange={(event) => { setQuery(event.target.value); void load(event.target.value); }} placeholder={`Search ${title.toLowerCase()}...`} /></div><div className="divide-y divide-border/50">{entities.map((entity) => <div key={entity.id} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center"><div className="flex min-w-0 flex-1 items-center gap-3">{entity.image_url ? <img className="h-10 w-10 rounded-full object-cover" src={entity.image_url} alt="" /> : <div className="flex h-10 w-10 items-center justify-center rounded-full bg-muted"><UserRound className="h-5 w-5 text-muted-foreground" /></div>}<div className="min-w-0"><p className="truncate font-medium">{entity.name}</p><p className="text-sm text-muted-foreground">{entity.quality}</p><details className="text-xs text-muted-foreground"><summary className="cursor-pointer">Why?</summary>{entity.explanation}{entity.evidence_count > 0 && ` Based on ${entity.evidence_count} observed ${role === "producer" ? "tracks" : "sets"}.`}</details></div></div><div className="flex items-center gap-2"><label className="sr-only" htmlFor={`preference-${entity.id}-${role}`}>How often to use {entity.name} as a {role}</label><select id={`preference-${entity.id}-${role}`} className="h-9 rounded-md border border-input bg-background px-3 text-sm" value={entity.preference ?? "default"} onChange={(event) => void setPreference(entity, event.target.value as Preference | "default")} disabled={busy === entity.id}><option value="block">Block</option><option value="less">Less often</option><option value="default">Use normally</option><option value="more">Use more</option><option value="favorite">Favorite</option></select><Button variant="ghost" size="icon" title="Refresh Tidal metadata" onClick={() => void refresh(entity)} disabled={busy === entity.id}>{busy === entity.id ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}</Button></div></div>)}{entities.length === 0 && <p className="py-8 text-center text-sm text-muted-foreground">No {title.toLowerCase()} found.</p>}</div></CardContent></Card>;
}

export function RankingsView() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [status, setStatus] = useState<"saving" | "saved" | "error">("saved");
  const [refreshVersion, setRefreshVersion] = useState(0);
  const version = useRef(0);
  useEffect(() => { fetch("/api/v1/taste/profile").then((response) => response.json() as Promise<Profile>).then(setProfile); }, []);
  useEffect(() => { if (!profile) return; const request = ++version.current; // eslint-disable-next-line react-hooks/set-state-in-effect
    setStatus("saving"); const timer = window.setTimeout(async () => { try { const save = await fetch("/api/v1/taste/profile", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(profile) }); const next = await fetch("/api/v1/taste/preview", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(profile) }); if (!save.ok || !next.ok) throw new Error("save failed"); const result = await next.json() as Preview; if (request === version.current) { setPreview(result); setStatus("saved"); setRefreshVersion((current) => current + 1); } } catch { if (request === version.current) setStatus("error"); } }, 300); return () => window.clearTimeout(timer); }, [profile]);
  const update = (key: keyof Profile, value: number) => setProfile((current) => current ? { ...current, [key]: value } : current);
  if (!profile) return <div className="p-8 text-center text-muted-foreground">Loading Taste Lab...</div>;
  const statusText = status === "saving" ? "Saving changes..." : status === "error" ? "Could not save changes" : "Saved";
  const plannedCount = preview ? preview.proven_anchors + preview.exploration_anchors : null;
  return <div className="pb-24"><PageHeader><div><PageHeaderTitle>Taste Lab</PageHeaderTitle><PageHeaderDescription>Shape future digs and correct individual producers or selectors.</PageHeaderDescription></div><p className={`text-sm ${status === "error" ? "text-destructive" : "text-muted-foreground"}`}>{status === "saved" && <Check className="mr-1 inline h-4 w-4 text-primary" />}{statusText}</p></PageHeader><div className="mx-auto max-w-6xl space-y-6 px-4 sm:px-8"><div className="grid gap-6 lg:grid-cols-[1.1fr_0.9fr]"><Card className="order-first bg-primary/[0.03] lg:order-2"><CardHeader><CardTitle>Your next dig</CardTitle><CardDescription>{plannedCount === null ? "Updating your next dig..." : `${plannedCount} producers and selectors will be searched.`}</CardDescription></CardHeader><CardContent className="grid grid-cols-2 gap-3"><div className="rounded-md bg-background/60 p-3"><p className="font-semibold">{preview?.proven_anchors ?? "-"}</p><p className="text-xs text-muted-foreground">known picks</p></div><div className="rounded-md bg-background/60 p-3"><p className="font-semibold">{preview?.exploration_anchors ?? "-"}</p><p className="text-xs text-muted-foreground">new selectors</p></div></CardContent></Card><Card className="lg:order-1"><CardHeader><CardTitle>Shape your next dig</CardTitle><CardDescription>Move a dial to see and save the change immediately.</CardDescription></CardHeader><CardContent>{controls.map((control) => <ProfileControl key={control.key} control={control} value={profile[control.key]} onChange={(value) => update(control.key, value)} />)}</CardContent></Card></div><Tabs defaultValue="producers"><TabsList><TabsTrigger value="producers">Producers</TabsTrigger><TabsTrigger value="selectors">Selectors</TabsTrigger></TabsList><TabsContent value="producers" className="mt-4"><EntityList role="producer" refreshVersion={refreshVersion} onChanged={() => setRefreshVersion((current) => current + 1)} /></TabsContent><TabsContent value="selectors" className="mt-4"><EntityList role="selector" refreshVersion={refreshVersion} onChanged={() => setRefreshVersion((current) => current + 1)} /></TabsContent></Tabs></div></div>;
}

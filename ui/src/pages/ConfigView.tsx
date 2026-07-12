import React, { useEffect, useRef, useState } from "react";
import { Check, CircleAlert, Palette, RotateCcw } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { StringListEditor } from "@/components/ui/string-list-editor";
import { PageHeader, PageHeaderDescription, PageHeaderGroup, PageHeaderTitle } from "@/components/ui/page-header";
import { AccentColor, BaseColor, useTheme } from "@/components/theme-provider";
import { apiUrl } from "@/lib/api";

type ConfigValue = string | number | boolean | null | ConfigValue[] | { [key: string]: ConfigValue };
type AppConfig = { [key: string]: ConfigValue };
type SaveState = "idle" | "saving" | "saved" | "error";

const baseColors: { id: BaseColor; name: string; swatch: string }[] = [
  { id: "slate", name: "Slate", swatch: "bg-slate-500" },
  { id: "gray", name: "Gray", swatch: "bg-gray-500" },
  { id: "zinc", name: "Zinc", swatch: "bg-zinc-500" },
  { id: "neutral", name: "Neutral", swatch: "bg-neutral-500" },
  { id: "stone", name: "Stone", swatch: "bg-stone-500" },
];

const accentColors: { id: AccentColor; name: string; swatch: string }[] = [
  { id: "monochrome", name: "Monochrome", swatch: "bg-zinc-100" },
  { id: "red", name: "Red", swatch: "bg-red-500" },
  { id: "orange", name: "Orange", swatch: "bg-orange-500" },
  { id: "amber", name: "Amber", swatch: "bg-amber-500" },
  { id: "yellow", name: "Yellow", swatch: "bg-yellow-400" },
  { id: "lime", name: "Lime", swatch: "bg-lime-500" },
  { id: "green", name: "Green", swatch: "bg-green-500" },
  { id: "emerald", name: "Emerald", swatch: "bg-emerald-500" },
  { id: "teal", name: "Teal", swatch: "bg-teal-500" },
  { id: "cyan", name: "Cyan", swatch: "bg-cyan-500" },
  { id: "sky", name: "Sky", swatch: "bg-sky-500" },
  { id: "blue", name: "Blue", swatch: "bg-blue-500" },
  { id: "indigo", name: "Indigo", swatch: "bg-indigo-500" },
  { id: "violet", name: "Violet", swatch: "bg-violet-500" },
  { id: "purple", name: "Purple", swatch: "bg-purple-500" },
  { id: "fuchsia", name: "Fuchsia", swatch: "bg-fuchsia-500" },
  { id: "pink", name: "Pink", swatch: "bg-pink-500" },
  { id: "rose", name: "Rose", swatch: "bg-rose-500" },
];

export function ConfigView() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const saveTimer = useRef<number | undefined>(undefined);
  const { baseColor, setBaseColor, accentColor, setAccentColor } = useTheme();

  useEffect(() => {
    fetch(apiUrl("/api/v1/config"))
      .then((res) => res.json())
      .then(setConfig)
      .catch(() => setSaveState("error"));
  }, []);

  useEffect(() => () => window.clearTimeout(saveTimer.current), []);

  const save = async (nextConfig: AppConfig) => {
    setSaveState("saving");
    try {
      const res = await fetch(apiUrl("/api/v1/config"), {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          library: nextConfig.library,
        }),
      });
      if (!res.ok) throw new Error("Unable to save settings");
      setSaveState("saved");
      window.setTimeout(() => setSaveState((state) => state === "saved" ? "idle" : state), 1800);
    } catch {
      setSaveState("error");
    }
  };

  const scheduleSave = (nextConfig: AppConfig) => {
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => void save(nextConfig), 450);
  };

  const updateNestedConfig = (path: string[], value: ConfigValue) => {
    setConfig((previous) => {
      if (!previous) return previous;
      const next = structuredClone(previous);
      let current: AppConfig = next;
      for (const key of path.slice(0, -1)) {
        if (typeof current[key] !== "object" || current[key] === null || Array.isArray(current[key])) current[key] = {};
        current = current[key] as AppConfig;
      }
      current[path[path.length - 1]] = value;
      scheduleSave(next);
      return next;
    });
  };

  const getValue = <T,>(path: string[], fallback: T): T => {
    let current: ConfigValue | undefined = config;
    for (const key of path) {
      if (typeof current !== "object" || current === null || Array.isArray(current)) return fallback;
      current = current[key];
    }
    return current === undefined ? fallback : current as T;
  };

  const saveLabel = {
    idle: "",
    saving: "Saving changes...",
    saved: "All changes saved",
    error: "Could not save changes",
  }[saveState];

  if (!config) return <div className="p-8 text-center text-muted-foreground">Loading settings...</div>;

  return <div className="pb-16 sm:pb-24">
    <PageHeader>
      <div>
        <PageHeaderTitle>Settings</PageHeaderTitle>
        <PageHeaderDescription>Appearance and collection exceptions.</PageHeaderDescription>
      </div>
      {saveState !== "idle" && <PageHeaderGroup><p aria-live="polite" className={`flex items-center gap-2 text-sm ${saveState === "error" ? "text-destructive" : "text-muted-foreground"}`}>
        {saveState === "error" ? <CircleAlert className="size-4" /> : saveState === "saved" ? <Check className="size-4 text-decision-save" /> : <RotateCcw className="size-4" />} {saveLabel}
      </p></PageHeaderGroup>}
    </PageHeader>

    <div className="mx-auto w-full max-w-5xl space-y-6 px-4 sm:px-8">
      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2"><Palette className="size-5 text-primary" /> Appearance</CardTitle><CardDescription>Saved in this browser.</CardDescription></CardHeader>
        <CardContent className="space-y-7">
          <ThemeChoices title="Background" choices={baseColors} selected={baseColor} onSelect={setBaseColor} />
          <ThemeChoices title="Accent color" choices={accentColors} selected={accentColor} onSelect={setAccentColor} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Collection exceptions</CardTitle><CardDescription>Fine-tune how Rekordbox artists and genres are read.</CardDescription></CardHeader>
        <CardContent className="divide-y divide-border">
          <ListField label="Keep artist names together" description="For one act with “&” or “x” in its name, such as Walker & Royce." path={["library", "preserved_duos"]} placeholder="Add artist..." value={getValue(["library", "preserved_duos"], [])} onChange={(value) => updateNestedConfig(["library", "preserved_duos"], value)} />
          <ListField label="Ignore artists" description="Exclude artists such as sample-pack publishers." path={["library", "rekordbox_ignored_artists"]} placeholder="Add artist..." value={getValue(["library", "rekordbox_ignored_artists"], [])} onChange={(value) => updateNestedConfig(["library", "rekordbox_ignored_artists"], value)} />
          <ListField label="Ignore genres" description="Exclude these genres from collection analysis." path={["library", "rekordbox_ignored_genres"]} placeholder="Add genre..." value={getValue(["library", "rekordbox_ignored_genres"], [])} onChange={(value) => updateNestedConfig(["library", "rekordbox_ignored_genres"], value)} />
        </CardContent>
      </Card>
    </div>
  </div>;
}

function ThemeChoices<T extends string>({ title, choices, selected, onSelect }: { title: string; choices: { id: T; name: string; swatch: string }[]; selected: T; onSelect: (value: T) => void }) {
  return <div className="space-y-3"><Label className="text-sm font-medium">{title}</Label><div className="grid grid-cols-3 gap-2 sm:grid-cols-5 md:grid-cols-6">{choices.map((choice) => <button key={choice.id} type="button" aria-pressed={selected === choice.id} onClick={() => onSelect(choice.id)} className={`flex items-center gap-2 rounded-md border px-3 py-2 text-left text-sm transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${selected === choice.id ? "border-primary bg-primary/10" : "border-border bg-background"}`}><span className={`size-3 shrink-0 rounded-full ${choice.swatch}`} /><span className="truncate">{choice.name}</span>{selected === choice.id && <Check className="ml-auto size-3.5 text-primary" />}</button>)}</div></div>;
}

function ListField({ label, description, placeholder, value, onChange }: { label: string; description: string; path: string[]; placeholder: string; value: string[]; onChange: (value: string[]) => void }) {
  return <div className="space-y-4 py-5"><div className="space-y-1"><Label className="text-sm font-medium">{label}</Label><p className="text-sm leading-snug text-muted-foreground">{description}</p></div><StringListEditor items={value} onChange={onChange} placeholder={placeholder} /></div>;
}

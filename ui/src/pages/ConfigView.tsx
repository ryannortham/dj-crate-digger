import React, { useEffect, useState } from "react";
import { Save, AlertCircle, Palette } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Slider } from "@/components/ui/slider";
import { Input } from "@/components/ui/input";
import { StringListEditor } from "@/components/ui/string-list-editor";

import { PageHeader, PageHeaderTitle, PageHeaderDescription, PageHeaderGroup } from "@/components/ui/page-header";
import { Badge } from "@/components/ui/badge";


import { useTheme, BaseColor, AccentColor } from "@/components/theme-provider";

export function ConfigView() {
  const [config, setConfig] = useState<any>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [saveStatus, setSaveStatus] = useState<"idle" | "saved" | "error">("idle");
  const { baseColor, setBaseColor, accentColor, setAccentColor } = useTheme();

  const baseColors: { id: BaseColor; name: string }[] = [
    { id: "slate", name: "Slate" },
    { id: "zinc", name: "Zinc" },
    { id: "neutral", name: "Neutral" },
    { id: "stone", name: "Stone" },
  ];

  const accentColors: { id: AccentColor; name: string }[] = [
    { id: "monochrome", name: "Monochrome" },
    { id: "red", name: "Red" },
    { id: "orange", name: "Orange" },
    { id: "amber", name: "Amber" },
    { id: "green", name: "Green" },
    { id: "cyan", name: "Cyan" },
    { id: "blue", name: "Blue" },
    { id: "violet", name: "Violet" },
    { id: "rose", name: "Rose" },
  ];

  useEffect(() => {
    fetch("http://localhost:8000/api/v1/config")
      .then((res) => res.json())
      .then((data) => setConfig(data))
      .catch((err) => console.error("Failed to load config:", err));
  }, []);

  if (!config) {
    return <div className="p-8 text-center text-muted-foreground animate-pulse">Loading configuration...</div>;
  }

  const handleSave = async () => {
    setIsSaving(true);
    setSaveStatus("idle");
    try {
      const payload = {
        curation: config.curation,
        priority: config.priority,
        reports: config.reports,
      };

      const res = await fetch("http://localhost:8000/api/v1/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (!res.ok) throw new Error("Failed to save");
      
      setSaveStatus("saved");
      setTimeout(() => setSaveStatus("idle"), 3000);
    } catch (err) {
      console.error(err);
      setSaveStatus("error");
    } finally {
      setIsSaving(false);
    }
  };

  const updateNestedConfig = (path: string[], value: any) => {
    setConfig((prev: any) => {
      const newConfig = { ...prev };
      let current = newConfig;
      for (let i = 0; i < path.length - 1; i++) {
        const key = path[i];
        if (current[key] === undefined || current[key] === null) {
          current[key] = {};
        }
        current[key] = { ...current[key] };
        current = current[key];
      }
      current[path[path.length - 1]] = value;
      return newConfig;
    });
  };

  const getNestedValue = <T,>(path: string[], fallback: T): T => {
    let current = config;
    for (const key of path) {
      if (current === undefined || current === null) return fallback;
      current = current[key];
    }
    return current !== undefined ? current as T : fallback;
  };

  const renderSliderDial = (label: string, description: string, path: string[], max: number = 100) => {
    const value = getNestedValue<number>(path, 0);

    return (
      <div className="space-y-4 pt-4 pb-6">
        <div className="flex justify-between items-start">
          <div className="space-y-1 pr-4">
            <Label className="text-base font-medium text-foreground">{label}</Label>
            <p className="text-sm text-muted-foreground leading-snug">{description}</p>
          </div>
          <Badge variant="outline" className="tabular-nums text-primary border-primary/20 bg-primary/10 px-2.5 py-0.5">
            {value}
          </Badge>
        </div>
        <Slider 
          value={[value]} 
          max={max} 
          step={1}
          onValueChange={(vals) => updateNestedConfig(path, vals[0])}
        />
      </div>
    );
  };

  
  const renderListEditor = (label: string, description: string, path: string[], placeholder: string = "Add item...") => {
    const value = getNestedValue<string[]>(path, []);

    return (
      <div className="flex flex-col gap-4 pt-4 pb-6">
        <div className="space-y-1">
          <Label className="text-base font-medium text-foreground">{label}</Label>
          <p className="text-sm text-muted-foreground leading-snug">{description}</p>
        </div>
        <div className="pl-1">
          <StringListEditor 
            items={value}
            onChange={(items) => updateNestedConfig(path, items)}
            placeholder={placeholder}
          />
        </div>
      </div>
    );
  };

  const renderInputDial = (label: string, description: string, path: string[], fallback: number = 0) => {
    const value = getNestedValue<number>(path, fallback);

    return (
      <div className="flex flex-col sm:flex-row sm:justify-between sm:items-center gap-4 pt-4 pb-6">
        <div className="space-y-1">
          <Label className="text-base font-medium text-foreground">{label}</Label>
          <p className="text-sm text-muted-foreground leading-snug">{description}</p>
        </div>
        <div className="w-32 shrink-0">
          <Input 
            type="number" 
            value={value} 
            onChange={(e) => updateNestedConfig(path, parseFloat(e.target.value) || 0)}
          />
        </div>
      </div>
    );
  };

  return (
    <div className="pb-24">
      
      <PageHeader>
        <div>
          <PageHeaderTitle>Settings</PageHeaderTitle>
          <PageHeaderDescription>Adjust how the discovery engine evaluates and scores new music.</PageHeaderDescription>
        </div>
        <PageHeaderGroup>
          {saveStatus === "error" && (
            <span className="text-destructive text-sm flex items-center font-medium"><AlertCircle className="w-4 h-4 mr-1"/> Error saving</span>
          )}
          {saveStatus === "saved" && (
            <span className="text-decision-save text-sm font-medium">Changes saved!</span>
          )}
          <Button onClick={handleSave} disabled={isSaving} className="min-w-[120px]">
            {isSaving ? (
              "Saving..."
            ) : (
              <><Save className="w-4 h-4 mr-2" /> Save</>
            )}
          </Button>
        </PageHeaderGroup>
      </PageHeader>

      <div className="px-8 max-w-5xl mx-auto w-full space-y-8">

        {/* 0. Appearance */}
        <Card>
          <CardHeader className="bg-muted/10 border-b border-border/50">
            <CardTitle className="flex items-center gap-2"><Palette className="w-5 h-5 text-primary" /> Appearance</CardTitle>
            <CardDescription>
              Local display settings for the web UI.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 p-6 divide-y divide-border/50">
            <div className="flex flex-col sm:flex-row sm:justify-between sm:items-center gap-4 pt-4 pb-6">
              <div className="space-y-1">
                <Label className="text-base font-medium text-foreground">Base Color</Label>
                <p className="text-sm text-muted-foreground leading-snug">Choose the background tint.</p>
              </div>
              <div className="shrink-0 flex flex-wrap gap-2 justify-end max-w-[300px]">
                {baseColors.map(t => (
                  <Button 
                    key={t.id} 
                    variant={baseColor === t.id ? "default" : "outline"} 
                    size="sm"
                    className="text-xs"
                    onClick={() => setBaseColor(t.id)}
                  >
                    {t.name}
                  </Button>
                ))}
              </div>
            </div>

            <div className="flex flex-col sm:flex-row sm:justify-between sm:items-center gap-4 pt-4 pb-6">
              <div className="space-y-1">
                <Label className="text-base font-medium text-foreground">Accent Color</Label>
                <p className="text-sm text-muted-foreground leading-snug">Choose an accent color.</p>
              </div>
              <div className="shrink-0 flex flex-wrap gap-2 justify-end max-w-[300px]">
                {accentColors.map(t => (
                  <Button 
                    key={t.id} 
                    variant={accentColor === t.id ? "default" : "outline"} 
                    size="sm"
                    className="text-xs"
                    onClick={() => setAccentColor(t.id)}
                  >
                    {t.name}
                  </Button>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>

        {/* 1. Final Queue Score Breakdown */}
        <Card>
          <CardHeader className="bg-muted/10 border-b border-border/50">
            <CardTitle>Final Queue Score</CardTitle>
            <CardDescription>
              These weights combine to determine the final 1-100 score shown in your Review Queue. 
              (They should ideally sum up to 100%).
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 p-6 divide-y divide-border/50">
            {renderSliderDial(
              "Producer Weight (%)", 
              "How much of the final score relies on the track's producer. This combines your Local Library Affinity for the artist with your past queue feedback.", 
              ["curation", "rules", "producer_weight"]
            )}
            {renderSliderDial(
              "Selector Weight (%)", 
              "How much of the final score relies on your trust in the DJ who played the track.", 
              ["curation", "rules", "selector_weight"]
            )}
            {renderSliderDial(
              "Set Count Weight (%)", 
              "How much of the final score relies on how many different sets the track was played in.", 
              ["curation", "rules", "set_count_weight"]
            )}
          </CardContent>
        </Card>

        {/* 2. Queue Aging & Gravity */}
        <Card>
          <CardHeader className="bg-muted/10 border-b border-border/50">
            <CardTitle>Queue Aging & Gravity</CardTitle>
            <CardDescription>Configure how fast tracks fall down the queue over time and when they should be automatically dismissed.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 p-6 divide-y divide-border/50">
            <div className="space-y-4 pt-4 pb-6">
              <div className="flex justify-between items-start">
                <div className="space-y-1 pr-4">
                  <Label className="text-base font-medium text-foreground">Base Gravity</Label>
                  <p className="text-sm text-muted-foreground leading-snug">Controls how quickly a track's score decays. Higher gravity = faster drop-off. Tracks with positive entity feedback will automatically experience lower gravity.</p>
                </div>
                <Badge variant="outline" className="tabular-nums text-primary border-primary/20 bg-primary/10 px-2.5 py-0.5">
                  {getNestedValue(["reports", "queue_gravity_base"], 1.8)}
                </Badge>
              </div>
              <Slider 
                value={[getNestedValue(["reports", "queue_gravity_base"], 1.8) * 10]} 
                max={30} 
                min={10}
                step={1}
                onValueChange={(vals) => updateNestedConfig(["reports", "queue_gravity_base"], vals[0] / 10)}
              />
            </div>
            {renderInputDial(
              "Auto-Dismiss Days", 
              "If a track sits in the queue for this many days without being reviewed, it will be automatically dismissed.", 
              ["reports", "queue_auto_dismiss_days"],
              90
            )}
          </CardContent>
        </Card>

        {/* 3. Set Count Sweet Spots */}
        <Card>
          <CardHeader className="bg-muted/10 border-b border-border/50">
            <CardTitle>Set Count Rules</CardTitle>
            <CardDescription>Configure how the agent interprets the hype around a track based on how often it's played.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 p-6 divide-y divide-border/50">
            <div className="flex flex-col sm:flex-row sm:justify-between sm:items-center gap-4 pt-4 pb-6">
              <div className="space-y-1">
                <Label className="text-base font-medium text-foreground">Ideal Set Range (Sweet Spot)</Label>
                <p className="text-sm text-muted-foreground leading-snug">The ideal number of sets a track should appear in to be considered a 'hidden gem'. Tracks outside this range lose points.</p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <Input 
                  type="number" 
                  className="w-20"
                  value={getNestedValue(["curation", "rules", "sweet_spot_min_sets"], 2)} 
                  onChange={(e) => updateNestedConfig(["curation", "rules", "sweet_spot_min_sets"], parseInt(e.target.value) || 0)}
                />
                <span className="text-muted-foreground text-sm font-medium">to</span>
                <Input 
                  type="number" 
                  className="w-20"
                  value={getNestedValue(["curation", "rules", "sweet_spot_max_sets"], 4)} 
                  onChange={(e) => updateNestedConfig(["curation", "rules", "sweet_spot_max_sets"], parseInt(e.target.value) || 0)}
                />
              </div>
            </div>
            {renderInputDial(
              "Overexposure Threshold", 
              "If a track is played more than this many times, consider it 'overplayed' and heavily penalize its score.", 
              ["curation", "rules", "overexposed_threshold"],
              5
            )}
          </CardContent>
        </Card>
        
        {/* 3. Local Library Affinity (Rekordbox) */}
        <Card>
          <CardHeader className="bg-muted/10 border-b border-border/50">
            <CardTitle>Local Library Affinity</CardTitle>
            <CardDescription>How the agent determines which producers you like based on analyzing your local Rekordbox collection.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 p-6 divide-y divide-border/50">
            {renderSliderDial(
              "Tracks in Collection", 
              "How much to favor artists that have a high volume of unique tracks in your local library.", 
              ["priority", "weights", "track_count"]
            )}
            {renderSliderDial(
              "Local Play Count", 
              "How much to favor artists whose tracks you have physically played the most times.", 
              ["priority", "weights", "play_count"]
            )}
            {renderSliderDial(
              "Highly Rated Tracks", 
              "How much to prioritize artists that have a high number of starred/rated tracks in your library.", 
              ["priority", "weights", "rating"]
            )}
          </CardContent>
        </Card>


        {/* Parsing & Filtering */}
        <Card>
          <CardHeader className="bg-muted/10 border-b border-border/50">
            <CardTitle>Parsing & Filtering</CardTitle>
            <CardDescription>Configure how artists are parsed and what gets ignored from your local library.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 p-6 divide-y divide-border/50">
            {renderListEditor(
              "Preserved Artist Duos",
              "Artists that contain an '&' or 'x' but should NOT be split into separate acts (e.g., 'Walker & Royce').",
              ["library", "preserved_duos"],
              "Add duo..."
            )}
            {renderListEditor(
              "Ignored Artists",
              "Artists to completely ignore when scanning your local Rekordbox library (e.g., sample packs).",
              ["library", "rekordbox_ignored_artists"],
              "Add artist..."
            )}
            {renderListEditor(
              "Ignored Genres",
              "Genres to completely ignore when scanning your local library.",
              ["library", "rekordbox_ignored_genres"],
              "Add genre..."
            )}
          </CardContent>
        </Card>

        {/* 4. Agent Limits & Thresholds */}
        <Card>
          <CardHeader className="bg-muted/10 border-b border-border/50">
            <CardTitle>Agent Limits & Matching</CardTitle>
            <CardDescription>Technical boundaries controlling how deep the agent digs.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 p-6 divide-y divide-border/50">
            {renderInputDial(
              "Max Candidates per Dig", 
              "The maximum number of tracks the agent will attempt to pull and evaluate in a single run.", 
              ["curation", "max_candidates_per_run"],
              100
            )}
            {renderSliderDial(
              "Text Match Strictness", 
              "How strict text-matching should be when linking tracks (0-100). Higher means fewer mismatches, but might miss slight title variations.", 
              ["curation", "fuzzy_threshold"]
            )}
          </CardContent>
        </Card>

      </div>
    </div>
  );
}

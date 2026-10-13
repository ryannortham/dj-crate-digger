import React, { useEffect, useState, useRef } from "react";
import { Play, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { PageHeader, PageHeaderTitle, PageHeaderDescription } from "@/components/ui/page-header";
import { apiUrl } from "@/lib/api";

type DigEvent = {
  type?: string;
  code?: string;
  title?: string;
  current?: number;
  total?: number;
  prefix?: string;
  artist?: string;
  candidate?: string;
  status?: string;
  event?: string;
  url?: string;
  reason?: string;
  loaded?: number;
  known?: number;
  old?: number;
  undated?: number;
  message?: string;
  summary?: {
    extracted?: number;
    status?: string;
    curation_status?: string;
    warnings?: Array<{ code?: string; message?: string }>;
  };
  decision?: { approved?: boolean };
};

type PlanSource = { name: string; role: string; kind: "primary" | "backfill"; reason: string };
type DiscoveryPlan = {
  id: number;
  sources: PlanSource[];
  primary_sources: PlanSource[];
  backfill_sources: PlanSource[];
  cooled_down_sources: number;
};

export function DigView() {
  const [selectors, setSelectors] = useState<string[]>([]);
  const [plan, setPlan] = useState<DiscoveryPlan | null>(null);
  const [inputValue, setInputValue] = useState("");
  
  const [isRunning, setIsRunning] = useState(false);
  const [events, setEvents] = useState<DigEvent[]>([]);
  const [streamVersion, setStreamVersion] = useState(0);
  
  // Progress states
  const [phase, setPhase] = useState<string | null>(null);
  const [extractProgress, setExtractProgress] = useState({ current: 0, total: 0, prefix: "", artist: "", status: "" });
  const [enrichProgress, setEnrichProgress] = useState({ current: 0, total: 0, candidate: "", status: "" });
  const [curationProgress, setCurationProgress] = useState({ current: 0, total: 0, prefix: "", candidate: "" });
  const [tidalProgress, setTidalProgress] = useState({ current: 0, total: 0, prefix: "", candidate: "" });
  
  const feedEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetch(apiUrl("/api/v1/discovery-plans"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ selectors }),
    })
      .then(res => res.json() as Promise<DiscoveryPlan>)
      .then(setPlan)
      .catch(err => console.error("Error loading dig plan:", err));
  }, [selectors]);
  
  useEffect(() => {
    const eventSource = new EventSource(apiUrl("/api/v1/dig/stream"));
    
    eventSource.onmessage = (event) => {
        const data: DigEvent = JSON.parse(event.data);
        if (data.code === "NOT_RUNNING") {
            setIsRunning(false);
            eventSource.close();
            return;
        }

        setEvents(prev => [...prev, data]);

        if(data.type === "section_start") {
            setPhase(data.title ?? null);
        } else if (data.type === "extract_progress") {
            setExtractProgress({current: data.current ?? 0, total: data.total ?? 0, prefix: data.prefix ?? "", artist: data.artist ?? "", status: data.status ?? ""});
        } else if (data.type === "enrich_progress") {
            setEnrichProgress({current: data.current ?? 0, total: data.total ?? 0, candidate: data.candidate ?? "", status: data.status ?? ""});
        } else if (data.type === "curation_progress") {
            setCurationProgress({current: data.current ?? 0, total: data.total ?? 0, prefix: data.prefix ?? "", candidate: data.candidate ?? ""});
        } else if (data.type === "tidal_lookup_progress") {
            setTidalProgress({current: data.current ?? 0, total: data.total ?? 0, prefix: data.prefix ?? "", candidate: data.candidate ?? ""});
        }

        const terminal = data.type === "complete" || data.type === "error";
        setIsRunning(!terminal);
        if (terminal) {
            eventSource.close();
        }
    };

    eventSource.onerror = () => {
        eventSource.close();
    }
    
    return () => eventSource.close();
  }, [streamVersion]);

  const addSelector = (name: string) => {
      if(name && !selectors.includes(name)) {
          setSelectors([...selectors, name]);
          setInputValue("");
      }
  };
  
  const removeSelector = (name: string) => {
      setSelectors(selectors.filter(s => s !== name));
  };

  const startDig = async () => {
    if (!plan) return;
    try {
        const res = await fetch(apiUrl("/api/v1/dig"), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ plan_id: plan.id })
        });
        
        if (res.ok) {
            setIsRunning(true);
            setEvents([]);
            setPhase("Starting Dig Pipeline...");
            setExtractProgress({ current: 0, total: 0, prefix: "", artist: "", status: "" });
            setEnrichProgress({ current: 0, total: 0, candidate: "", status: "" });
            setCurationProgress({ current: 0, total: 0, prefix: "", candidate: "" });
            setTidalProgress({ current: 0, total: 0, prefix: "", candidate: "" });
            setStreamVersion(version => version + 1);
        }
    } catch(err) {
        console.error("Failed to start dig", err);
    }
  };

  const startAnotherDig = () => {
    setEvents([]);
    setPhase(null);
    setExtractProgress({ current: 0, total: 0, prefix: "", artist: "", status: "" });
    setEnrichProgress({ current: 0, total: 0, candidate: "", status: "" });
    setCurationProgress({ current: 0, total: 0, prefix: "", candidate: "" });
    setTidalProgress({ current: 0, total: 0, prefix: "", candidate: "" });
  };

  return (
    <div className="pb-24">
      <PageHeader>
        <div>
          <PageHeaderTitle>Dig for Tracks</PageHeaderTitle>
          <PageHeaderDescription>Discover new music from tracklists</PageHeaderDescription>
        </div>
      </PageHeader>
      
      <div className="px-8 max-w-5xl mx-auto w-full space-y-6">
        {!isRunning && events.length === 0 ? (
        <Card className="p-6">
            <h3 className="text-lg font-medium mb-4 flex items-center gap-2">
                <Search className="w-5 h-5 text-muted-foreground" />
                Your next dig
            </h3>
            <p className="text-sm text-muted-foreground mb-4">
                Searches are led by producers in your collection. Selectors appear only after their discoveries reach your collection or you choose them.
            </p>
            {plan && plan.sources.length > 0 && (
              <div className="mb-6 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Primary</p>
                {plan.primary_sources.map((source) => <div key={`${source.role}:${source.name}`} className="flex items-center justify-between gap-4 rounded-md bg-muted/30 px-3 py-2 text-sm"><span className="font-medium">{source.name}</span><span className="text-right text-muted-foreground">{source.reason}</span></div>)}
                {plan.backfill_sources.length > 0 && <p className="pt-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Backfill if needed</p>}
                {plan.backfill_sources.map((source) => <div key={`${source.role}:${source.name}`} className="flex items-center justify-between gap-4 rounded-md bg-muted/20 px-3 py-2 text-sm"><span className="font-medium">{source.name}</span><span className="text-right text-muted-foreground">{source.reason}</span></div>)}
                {plan.cooled_down_sources > 0 && <p className="text-xs text-muted-foreground">{plan.cooled_down_sources} recently searched source{plan.cooled_down_sources === 1 ? "" : "s"} filtered before planning.</p>}
              </div>
            )}
            <p className="text-sm font-medium mb-3">Add a source</p>
            
            <div className="flex gap-2 mb-4">
                <input 
                    type="text" 
                    value={inputValue}
                    onChange={(e) => setInputValue(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && addSelector(inputValue)}
                    placeholder="Enter DJ name..."
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                />
                <Button onClick={() => addSelector(inputValue)}>Add</Button>
            </div>
            
            {selectors.length > 0 && (
                <div className="flex flex-wrap gap-2 mb-6 p-4 bg-muted/30 rounded-lg">
                    {selectors.map(s => (
                        <Badge key={s} variant="secondary" className="px-3 py-1 cursor-pointer hover:bg-destructive hover:text-destructive-foreground transition-colors" onClick={() => removeSelector(s)}>
                            {s} &times;
                        </Badge>
                    ))}
                </div>
            )}
            
            <Button onClick={startDig} disabled={!plan} size="lg" className="w-full font-bold">
                <Play className="w-4 h-4 mr-2" /> Start Dig
            </Button>
        </Card>
      ) : (
        <div className="space-y-4">
            <div className="bg-card border border-border/50 p-6 rounded-lg">
                <h3 className="text-lg font-bold mb-2 text-primary animate-pulse">{phase || "Connecting..."}</h3>
                
                {phase === "Extracting 1001tracklists" && extractProgress.total > 0 && (
                    <div className="mb-4">
                        <div className="flex justify-between text-xs text-muted-foreground mb-1">
                            <span className="truncate pr-4">Searching: {extractProgress.artist} - {extractProgress.status}</span>
                            <span className="shrink-0">{extractProgress.current} / {extractProgress.total}</span>
                        </div>
                        <Progress value={(extractProgress.current / extractProgress.total) * 100} className="h-2" />
                    </div>
                )}
                
                {enrichProgress.total > 0 && (
                    <div className="mb-4">
                        <div className="flex justify-between text-xs text-muted-foreground mb-1">
                            <span className="truncate pr-4">Enriching metadata: {enrichProgress.candidate} ({enrichProgress.status})</span>
                            <span className="shrink-0">{enrichProgress.current} / {enrichProgress.total}</span>
                        </div>
                        <Progress value={(enrichProgress.current / enrichProgress.total) * 100} className="h-2" />
                    </div>
                )}
                
                {curationProgress.total > 0 && (
                    <div className="mb-4">
                        <div className="flex justify-between text-xs text-muted-foreground mb-1">
                            <span className="truncate pr-4">Curating: {curationProgress.candidate}</span>
                            <span className="shrink-0">{curationProgress.current} / {curationProgress.total}</span>
                        </div>
                        <Progress value={(curationProgress.current / curationProgress.total) * 100} className="h-2" />
                    </div>
                )}
                
                {tidalProgress.total > 0 && (
                    <div className="mb-4">
                        <div className="flex justify-between text-xs text-muted-foreground mb-1">
                            <span className="truncate pr-4">Matching: {tidalProgress.candidate}</span>
                            <span className="shrink-0">{tidalProgress.current} / {tidalProgress.total}</span>
                        </div>
                        <Progress value={(tidalProgress.current / tidalProgress.total) * 100} className="h-2" />
                    </div>
                )}
            </div>
            
            <div className="bg-black text-green-400 p-4 rounded-lg font-mono text-sm h-[400px] overflow-y-auto shadow-inner border border-border/50">
                {events.map((e, i) => (
                    <div key={i} className="mb-2 opacity-90">
                        {e.type === "section_start" && <span className="text-blue-400 font-bold">\n== {e.title} ==</span>}
                        {e.type === "success" && <span>[OK] {e.message}</span>}
                        {e.type === "extract_progress" && (
                            <span className={e.event === "set_loaded" ? "text-green-300" : e.event === "set_skipped" ? "text-slate-400" : e.event === "artist_done" && e.loaded === 0 ? "text-amber-300" : "text-cyan-300"}>
                                {e.event === "artist_start" && `Searching ${e.artist}`}
                                {e.event === "set_loaded" && `Loaded set for ${e.artist}: ${e.status}`}
                                {e.event === "set_skipped" && `Skipped a ${e.reason} set for ${e.artist}`}
                                {e.event === "artist_done" && `${e.artist}: ${e.status}`}
                                {e.event === "aborted" && `Extraction stopped: ${e.status}`}
                            </span>
                        )}
                        {e.type === "curation_progress" && (
                            <span className={e.prefix === "failed" ? "text-red-400 font-bold" : e.prefix === "retry" || e.prefix === "shadow-failed" ? "text-amber-300" : e.decision?.approved ? "text-green-300" : "text-amber-400"}>
                                {e.prefix === "failed" ? "✗" : e.decision?.approved ? "✓" : "→"} {e.candidate}
                            </span>
                        )}
                        {e.type === "complete" && e.summary?.status === "completed_with_warnings" && (
                            <div className="text-amber-300 font-bold">
                                <div>\nDIG FINISHED WITH WARNINGS — no fallback scores were published.</div>
                                {e.summary.warnings?.map((warning, warningIndex) => (
                                    <div key={warningIndex} className="font-normal mt-1">
                                        {warning.message ?? warning.code}
                                    </div>
                                ))}
                            </div>
                        )}
                        {e.type === "complete" && e.summary?.status !== "completed_with_warnings" && <span className="text-yellow-400 font-bold">\nDIG COMPLETE! Extracted: {e.summary?.extracted}</span>}
                        {e.type === "error" && <span className="text-red-500 font-bold">ERROR: {e.message}</span>}
                    </div>
                ))}
                <div ref={feedEndRef} />
            </div>
            
            {!isRunning && events.length > 0 && (
                <div className="flex flex-col gap-3 sm:flex-row">
                    <Button onClick={startAnotherDig} size="lg" className="flex-1">
                        <Play className="w-4 h-4 mr-2" /> Start another dig
                    </Button>
                    <Button onClick={() => window.location.href = '/'} variant="outline" size="lg" className="flex-1">
                        View recommendations
                    </Button>
                </div>
            )}
        </div>
      )}
      </div>
    </div>
  );
}

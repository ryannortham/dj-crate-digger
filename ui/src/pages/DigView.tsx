import React, { useEffect, useState, useRef } from "react";
import { Loader2, Play, Terminal, History, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { PageHeader, PageHeaderTitle, PageHeaderDescription, PageHeaderGroup } from "@/components/ui/page-header";

export function DigView() {
  const [selectors, setSelectors] = useState<string[]>([]);
  const [availableSelectors, setAvailableSelectors] = useState<{name: string, count: number}[]>([]);
  const [inputValue, setInputValue] = useState("");
  
  const [isRunning, setIsRunning] = useState(false);
  const [events, setEvents] = useState<any[]>([]);
  
  // Progress states
  const [phase, setPhase] = useState<string | null>(null);
  const [extractProgress, setExtractProgress] = useState({ current: 0, total: 0, prefix: "", artist: "", status: "" });
  const [enrichProgress, setEnrichProgress] = useState({ current: 0, total: 0, candidate: "", status: "" });
  const [curationProgress, setCurationProgress] = useState({ current: 0, total: 0, prefix: "", candidate: "" });
  const [tidalProgress, setTidalProgress] = useState({ current: 0, total: 0, prefix: "", candidate: "" });
  
  const feedEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetch("http://localhost:8000/api/v1/metadata/selectors")
      .then(res => res.json())
      .then(data => {
         if(data.selectors) {
             setAvailableSelectors(data.selectors);
         }
      })
      .catch(err => console.error("Error fetching selectors:", err));
  }, []);
  
  useEffect(() => {
    // Check if dig is already running by trying to connect to stream
    const eventSource = new EventSource("http://localhost:8000/api/v1/dig/stream");
    
    eventSource.onmessage = (event) => {
        try {
            const data = JSON.parse(event.data);
            if(data.code === "NOT_RUNNING") {
                setIsRunning(false);
                eventSource.close();
            } else {
                setIsRunning(true);
            }
        } catch {
            // regular SSE error
        }
    };

    eventSource.onerror = () => {
        eventSource.close();
    }
    
    return () => eventSource.close();
  }, []);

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
    try {
        const res = await fetch("http://localhost:8000/api/v1/dig", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ selectors })
        });
        
        if (res.ok) {
            setIsRunning(true);
            setEvents([]);
            setPhase("Starting Dig Pipeline...");
            
            const eventSource = new EventSource("http://localhost:8000/api/v1/dig/stream");
            
            eventSource.onmessage = (event) => {
                const type = event.type;
                const data = JSON.parse(event.data);
                
                setEvents(prev => [...prev, data]);
                
                if(data.type === "section_start") {
                    setPhase(data.title);
                } else if (data.type === "extract_progress") {
                    setExtractProgress({current: data.current, total: data.total, prefix: data.prefix, artist: data.artist, status: data.status});
                } else if (data.type === "enrich_progress") {
                    setEnrichProgress({current: data.current, total: data.total, candidate: data.candidate, status: data.status});
                } else if (data.type === "curation_progress") {
                    setCurationProgress({current: data.current, total: data.total, prefix: data.prefix, candidate: data.candidate});
                } else if (data.type === "tidal_lookup_progress") {
                    setTidalProgress({current: data.current, total: data.total, prefix: data.prefix, candidate: data.candidate});
                } else if (data.type === "complete" || data.type === "error") {
                    setIsRunning(false);
                    eventSource.close();
                }
                
                feedEndRef.current?.scrollIntoView({ behavior: "smooth" });
            };
            
            eventSource.onerror = () => {
                eventSource.close();
            };
        }
    } catch(err) {
        console.error("Failed to start dig", err);
    }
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
                Target Selectors
            </h3>
            <p className="text-sm text-muted-foreground mb-4">
                Leave blank to use your automatic Rekordbox priority anchors. Otherwise, explicitly type DJ names to search their tracklists.
            </p>
            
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
            
            {availableSelectors.length > 0 && (
                <div className="mb-6">
                    <p className="text-xs text-muted-foreground mb-2 uppercase font-bold tracking-wider">Top Selectors in Database</p>
                    <div className="flex flex-wrap gap-2">
                        {availableSelectors.slice(0, 15).map(s => (
                            <Badge 
                                key={s.name} 
                                variant="outline" 
                                className="cursor-pointer hover:bg-primary hover:text-primary-foreground"
                                onClick={() => addSelector(s.name)}
                            >
                                {s.name}
                            </Badge>
                        ))}
                    </div>
                </div>
            )}
            
            <Button onClick={startDig} size="lg" className="w-full font-bold">
                <Play className="w-4 h-4 mr-2" /> Start Dig
            </Button>
        </Card>
      ) : (
        <div className="space-y-4">
            <div className="bg-card border border-border/50 p-6 rounded-lg">
                <h3 className="text-lg font-bold mb-2 text-primary animate-pulse">{phase || "Connecting..."}</h3>
                
                {extractProgress.total > 0 && (
                    <div className="mb-4">
                        <div className="flex justify-between text-xs text-muted-foreground mb-1">
                            <span className="truncate pr-4">Extracting: {extractProgress.artist} - {extractProgress.status}</span>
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
                        {e.type === "curation_progress" && (
                            <span className={e.decision?.approved ? "text-green-300" : "text-amber-400"}>
                                {e.decision?.approved ? "✓" : "→"} {e.candidate}
                            </span>
                        )}
                        {e.type === "complete" && <span className="text-yellow-400 font-bold">\nDIG COMPLETE! Extracted: {e.summary?.extracted}</span>}
                        {e.type === "error" && <span className="text-red-500 font-bold">ERROR: {e.message}</span>}
                    </div>
                ))}
                <div ref={feedEndRef} />
            </div>
            
            {!isRunning && events.length > 0 && (
                <Button onClick={() => window.location.href = '/queue'} size="lg" className="w-full">
                    View New Candidates
                </Button>
            )}
        </div>
      )}
      </div>
    </div>
  );
}

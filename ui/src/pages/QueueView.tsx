import React, { useEffect, useState, useCallback, useMemo } from "react";
import { Copy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackCard, TrackItem } from "@/components/ui/track-card";

export function QueueView() {
  const [queue, setQueue] = useState<TrackItem[]>([]);
  const [latestDate, setLatestDate] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [decisions, setDecisions] = useState<Record<number, number | undefined>>({});

  useEffect(() => {
    fetch("http://localhost:8000/api/v1/queue")
      .then((res) => res.json())
      .then((data) => {
        if (data && data.tracks) {
            setQueue(data.tracks);
            setLatestDate(data.latest_review_date);
            
            // Pre-populate decisions from backend if they exist (pending, approved, rejected)
            const initialDecisions: Record<number, number | undefined> = {};
            data.tracks.forEach((t: TrackItem) => {
               if (t.decision === "approved") initialDecisions[t.id] = 1;
               if (t.decision === "rejected") initialDecisions[t.id] = -1;
            });
            setDecisions(initialDecisions);
        } else if (Array.isArray(data)) {
            // Fallback for old API
            setQueue(data);
        }
        setLoading(false);
      })
      .catch((err) => {
        console.error("Error fetching queue:", err);
        setLoading(false);
      });
  }, []);

  const handleFeedback = useCallback(async (id: number, direction: number | undefined) => {
    setDecisions(prev => ({ ...prev, [id]: direction }));
    
    if (direction !== undefined) {
      try {
        await fetch(`http://localhost:8000/api/v1/candidates/${id}/feedback`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ direction }),
        });
      } catch (err) {
        console.error("Feedback failed:", err);
      }
    }
  }, []);

  const copyTidalUrls = () => {
    const urls = queue
      .map((item) => item.tidal_url)
      .filter((url): url is string => !!url);
    
    if (urls.length > 0) {
      navigator.clipboard.writeText(urls.join("\n"));
      alert(`Copied ${urls.length} Tidal URLs to clipboard!`);
    } else {
        alert("No valid Tidal URLs found in queue.");
    }
  };

  const { added, disliked, unreviewed } = useMemo(() => {
      let a = 0, d = 0, u = 0;
      queue.forEach(q => {
          const dec = decisions[q.id];
          if (dec === 1) a++;
          else if (dec === -1 || dec === 0) d++;
          else u++;
      });
      return { added: a, disliked: d, unreviewed: u };
  }, [queue, decisions]);

  const formattedDate = useMemo(() => {
      if (!latestDate) return "";
      const d = new Date(latestDate);
      const pad = (n: number) => n.toString().padStart(2, '0');
      return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }, [latestDate]);

  if (loading) {
    return <div className="p-8 text-center text-muted-foreground animate-pulse">Loading queue...</div>;
  }

  if (queue.length === 0) {
    return (
        <div className="p-8 text-center flex flex-col items-center justify-center h-[70vh]">
            <div className="w-16 h-16 bg-muted/30 rounded-full flex items-center justify-center mb-4">
              <span className="text-2xl text-muted-foreground">🎧</span>
            </div>
            <h2 className="text-2xl font-semibold tracking-tight mb-2 text-foreground">Queue is Empty</h2>
            <p className="text-muted-foreground">Run a dig to find new tracks and start reviewing.</p>
        </div>
    );
  }

  return (
    <div className="max-w-5xl mx-auto space-y-6 pb-24">
      {/* Sticky Header */}
      <div className="sticky top-0 z-50 bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60 border-b border-border pt-8 pb-4 px-8 mb-6">
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
            <div>
              <h1 className="text-3xl font-semibold tracking-tight text-foreground">
                New tracks
              </h1>
              {formattedDate && <p className="text-muted-foreground text-sm mt-1">{formattedDate}</p>}
            </div>
            
            <div className="flex flex-col sm:flex-row items-start sm:items-center gap-4">
              <div className="flex items-center gap-2 text-sm font-medium flex-wrap">
                <span className="bg-[hsl(var(--decision-save))]/10 text-[hsl(var(--decision-save))] px-2.5 py-0.5 rounded-full border border-[hsl(var(--decision-save))]/20">Added to crate: {added}</span>
                <span className="bg-[hsl(var(--decision-down))]/10 text-[hsl(var(--decision-down))] px-2.5 py-0.5 rounded-full border border-[hsl(var(--decision-down))]/20">Disliked: {disliked}</span>
                <span className="bg-muted/50 text-muted-foreground px-2.5 py-0.5 rounded-full border border-border/50">Unreviewed: {unreviewed}</span>
              </div>
              <Button onClick={copyTidalUrls} variant="secondary" className="shrink-0 font-semibold shadow-sm">
                <Copy className="mr-2 h-4 w-4" /> Copy URLs
              </Button>
            </div>
          </div>
      </div>

      <div className="px-8 grid gap-3">
        {queue.map((item, index) => {
          const decision = decisions[item.id];
          return (
            <div key={item.id}>
              <TrackCard 
                item={item} 
                index={index} 
                decision={decision}
                onFeedback={handleFeedback} 
              />
            </div>
          );
        })}
      </div>
    </div>
  );
}

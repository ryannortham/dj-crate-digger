import React, { useEffect, useState, useCallback, useMemo } from "react";
import { Copy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackCard, TrackItem } from "@/components/ui/track-card";
import { useTheme } from "@/components/theme-provider";

export function QueueView() {
  const [queue, setQueue] = useState<TrackItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [decisions, setDecisions] = useState<Record<number, number | undefined>>({});

  useEffect(() => {
    fetch("http://localhost:8000/api/v1/queue")
      .then((res) => res.json())
      .then((data) => {
        setQueue(data);
        setLoading(false);
      })
      .catch((err) => {
        console.error("Error fetching queue:", err);
        setLoading(false);
      });
  }, []);

  const handleFeedback = useCallback(async (id: number, direction: number | undefined) => {
    setDecisions(prev => ({ ...prev, [id]: direction }));
    
    // Only send to backend if it's a valid direction.
    // If it's undefined (toggled off), backend logic might need a 'clear' or we just ignore it.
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
    <div className="p-8 max-w-5xl mx-auto space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center pb-4 border-b border-border gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight text-foreground">Live Review Queue</h1>
          <div className="flex items-center gap-3 mt-1 text-sm text-muted-foreground">
            <span>Reviewing {queue.length} tracks</span>
          </div>
        </div>
        <Button onClick={copyTidalUrls} variant="secondary" className="shrink-0">
          <Copy className="mr-2 h-4 w-4" /> Copy Tidal URLs
        </Button>
      </div>

      <div className="grid gap-3">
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

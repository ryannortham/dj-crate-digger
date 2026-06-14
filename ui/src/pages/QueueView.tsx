import React, { useEffect, useState } from "react";
import { Copy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackCard, TrackItem } from "@/components/ui/track-card";

export function QueueView() {
  const [queue, setQueue] = useState<TrackItem[]>([]);
  const [loading, setLoading] = useState(true);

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

  const handleFeedback = async (id: number, direction: number) => {
    setQueue((prev) => prev.filter((item) => item.id !== id));
    try {
      await fetch(`http://localhost:8000/api/v1/candidates/${id}/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ direction }),
      });
    } catch (err) {
      console.error("Feedback failed:", err);
    }
  };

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
    return <div className="p-8 text-center text-muted-foreground">Loading queue...</div>;
  }

  if (queue.length === 0) {
    return (
        <div className="p-8 text-center flex flex-col items-center justify-center h-full">
            <h2 className="text-2xl font-semibold mb-2">Queue is Empty</h2>
            <p className="text-muted-foreground">Run a dig to find new tracks.</p>
        </div>
    );
  }

  return (
    <div className="p-8 max-w-5xl mx-auto space-y-6">
      <div className="flex justify-between items-center pb-4 border-b border-border">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Live Review Queue</h1>
          <p className="text-muted-foreground">Reviewing {queue.length} tracks</p>
        </div>
        <Button onClick={copyTidalUrls} variant="secondary">
          <Copy className="mr-2 h-4 w-4" /> Copy Tidal URLs
        </Button>
      </div>

      <div className="grid gap-6">
        {queue.map((item, index) => (
          <TrackCard 
            key={item.id} 
            item={item} 
            index={index} 
            onFeedback={handleFeedback} 
          />
        ))}
      </div>
    </div>
  );
}

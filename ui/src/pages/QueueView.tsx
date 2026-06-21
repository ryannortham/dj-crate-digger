import React, { useEffect, useState, useCallback, useMemo } from "react";
import { Copy, ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackCard, TrackItem } from "@/components/ui/track-card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

import { PageHeader, PageHeaderTitle, PageHeaderDescription, PageHeaderGroup } from "@/components/ui/page-header";
import { StatPill } from "@/components/ui/stat-pill";


export function QueueView() {
  const [queue, setQueue] = useState<TrackItem[]>([]);
  const [latestDate, setLatestDate] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [decisions, setDecisions] = useState<Record<number, number | undefined>>({});
  
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(20);

  useEffect(() => {
    setLoading(true);
    fetch(`http://localhost:8000/api/v1/queue?skip=${page * pageSize}&limit=${pageSize}`)
      .then((res) => res.json())
      .then((data) => {
        if (data && data.tracks) {
            setQueue(data.tracks);
            setLatestDate(data.latest_review_date);
            
            // Reset local user decisions; tracks in queue are unreviewed by definition
            setDecisions({});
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
  }, [page, pageSize]);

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
      <PageHeader>
        <div>
          <PageHeaderTitle>Queue</PageHeaderTitle>
          {formattedDate && <PageHeaderDescription>{formattedDate}</PageHeaderDescription>}
        </div>
        
        <PageHeaderGroup>
          <div className="flex items-center gap-2 flex-wrap">
            <StatPill variant="save" label="Added to crate" value={added} />
            <StatPill variant="down" label="Disliked" value={disliked} />
            <StatPill variant="muted" label="Unreviewed" value={unreviewed} />
          </div>
          <Button onClick={copyTidalUrls} variant="secondary" className="shrink-0">
            <Copy className="mr-2 h-4 w-4" /> Copy URLs
          </Button>
        </PageHeaderGroup>
      </PageHeader>

      <div className="px-8 grid gap-3">
        {queue.map((item, index) => {
          const decision = decisions[item.id];
          return (
            <div key={item.id}>
              <TrackCard 
                item={item} 
                index={page * pageSize + index} 
                decision={decision}
                onFeedback={handleFeedback} 
              />
            </div>
          );
        })}
      </div>

      {/* Pagination Controls */}
      <div className="px-8 flex items-center justify-between mt-8 border-t border-border pt-6">
        <div className="flex items-center gap-2">
          <span className="text-sm text-muted-foreground">Rows per page</span>
          <Select 
            value={pageSize.toString()} 
            onValueChange={(v) => { setPageSize(parseInt(v)); setPage(0); }}
          >
            <SelectTrigger className="w-[80px] h-8">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="10">10</SelectItem>
              <SelectItem value="20">20</SelectItem>
              <SelectItem value="50">50</SelectItem>
              <SelectItem value="100">100</SelectItem>
            </SelectContent>
          </Select>
        </div>
        
        <div className="flex items-center gap-2">
          <span className="text-sm text-muted-foreground mr-4">
            Page {page + 1}
          </span>
          <Button 
            variant="outline" 
            size="sm" 
            onClick={() => setPage(p => Math.max(0, p - 1))}
            disabled={page === 0}
          >
            <ChevronLeft className="h-4 w-4 mr-1" /> Prev
          </Button>
          <Button 
            variant="outline" 
            size="sm" 
            onClick={() => setPage(p => p + 1)}
            disabled={queue.length < pageSize}
          >
            Next <ChevronRight className="h-4 w-4 ml-1" />
          </Button>
        </div>
      </div>
    </div>
  );
}

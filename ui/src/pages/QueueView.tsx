import React, { useEffect, useState, useCallback, useMemo } from "react";
import { Loader2, ListMusic, ChevronDown, FolderOutput } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackCard, TrackItem } from "@/components/ui/track-card";
import { FilterBar } from "@/components/ui/filter-bar";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Filter } from "lucide-react";
import { cn } from "@/lib/utils";

import { PageHeader, PageHeaderTitle, PageHeaderDescription, PageHeaderGroup } from "@/components/ui/page-header";
import { StatPill } from "@/components/ui/stat-pill";
import { apiUrl } from "@/lib/api";

export function QueueView() {
  const [queue, setQueue] = useState<TrackItem[]>([]);
  const [latestDate, setLatestDate] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [decisions, setDecisions] = useState<Record<number, number | undefined>>({});
  const [isExporting, setIsExporting] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [isFilterOpen, setIsFilterOpen] = useState(false);
  
  // Filters
  const [artistsFilter, setArtistsFilter] = useState<string[]>([]);
  const [selectorsFilter, setSelectorsFilter] = useState<string[]>([]);
  const [genresFilter, setGenresFilter] = useState<string[]>([]);
  
  const fetchMore = useCallback(async (currentLength: number, reset = false) => {
    setLoadingMore(true);
    if (reset) {
        setLoading(true);
    }
    try {
      // Build query params
      const params = new URLSearchParams({
          skip: currentLength.toString(),
          limit: "50"
      });
      artistsFilter.forEach(a => params.append("artists", a));
      selectorsFilter.forEach(s => params.append("selectors", s));
      genresFilter.forEach(g => params.append("genres", g));

      const res = await fetch(apiUrl(`/api/v1/queue?${params.toString()}`));
      const data = await res.json();
      if (data && data.tracks) {
        if (data.tracks.length < 50) {
          setHasMore(false);
        } else {
            setHasMore(true);
        }
        
        if (reset) {
            setQueue(data.tracks);
        } else {
            setQueue(prev => [...prev, ...data.tracks]);
        }
        
        if (currentLength === 0) {
          setLatestDate(data.latest_review_date);
        }
      }
    } catch (err) {
      console.error("Error fetching queue:", err);
    } finally {
      setLoadingMore(false);
      setLoading(false);
    }
  }, [artistsFilter, selectorsFilter, genresFilter]);

  // Initial load or filter change
  useEffect(() => {
    // This effect synchronizes the queue with its filter state.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    fetchMore(0, true);
  }, [fetchMore]);

  const handleFilterChange = (artists: string[], selectors: string[], genres: string[]) => {
      setArtistsFilter(artists);
      setSelectorsFilter(selectors);
      setGenresFilter(genres);
  };

  const handleFeedback = useCallback(async (id: number, direction: number | undefined) => {
    setDecisions(prev => ({ ...prev, [id]: direction }));
    
    try {
      if (direction !== undefined) {
        const state = direction === 1 ? "positive" : direction === -1 ? "negative" : "dismissed";
        await fetch(apiUrl(`/api/v1/candidates/${id}/review`), {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ state }),
        });
      } else {
        await fetch(apiUrl(`/api/v1/candidates/${id}/review`), {
          method: "DELETE",
        });
      }
    } catch (err) {
      console.error("Feedback failed:", err);
    }
  }, []);

  const exportCrate = () => {
    const addedIds = Object.entries(decisions)
      .filter(([, dec]) => dec === 1)
      .map(([id]) => parseInt(id));
      
    const urls = queue
      .filter(item => addedIds.includes(item.id))
      .map(item => item.tidal_url)
      .filter((url): url is string => !!url);
    
    if (urls.length > 0) {
      navigator.clipboard.writeText(urls.join("\n"));
    }
    
    setIsExporting(true);
    
    setTimeout(() => {
      setQueue(prev => {
        const remaining = prev.filter(t => decisions[t.id] === undefined);
        // If we clear everything, we need to fetch more to refill the screen.
        if (remaining.length < 5 && hasMore) {
          fetchMore(remaining.length);
        }
        return remaining;
      });
      setDecisions({});
      setIsExporting(false);
    }, 1500); // 1.5s delay to show success animation
  };

  const { added, disliked, dismissed } = useMemo(() => {
      let a = 0, d = 0, x = 0;
      queue.forEach(q => {
          const dec = decisions[q.id];
          if (dec === 1) a++;
           else if (dec === -1) d++;
           else if (dec === 0) x++;
      });
      return { added: a, disliked: d, dismissed: x };
  }, [queue, decisions]);

  const formattedDate = useMemo(() => {
      if (!latestDate) return "";
      const d = new Date(latestDate);
      const pad = (n: number) => n.toString().padStart(2, '0');
      return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }, [latestDate]);

  if (loading && queue.length === 0) {
    return <div className="p-8 text-center text-muted-foreground animate-pulse">Loading recommendations...</div>;
  }

  if (queue.length === 0) {
    return (
        <div className="p-8 text-center flex flex-col items-center justify-center h-[70vh]">
            <div className="w-16 h-16 bg-muted/30 rounded-full flex items-center justify-center mb-4">
              <ListMusic className="w-8 h-8 text-muted-foreground" />
            </div>
            <h2 className="text-2xl font-semibold tracking-tight mb-2 text-foreground">Inbox is Empty</h2>
            <p className="text-muted-foreground">Run a dig to find new tracks and start reviewing.</p>
        </div>
    );
  }

  return (
    <div className="pb-24">
      {/* Sticky Header */}
      <PageHeader>
        <div>
          <PageHeaderTitle>Recommendations</PageHeaderTitle>
          {formattedDate && <PageHeaderDescription>{formattedDate}</PageHeaderDescription>}
        </div>
        
        <PageHeaderGroup>
          <div className="flex items-center gap-2 flex-wrap">
            <StatPill variant="save" label="Added to crate" value={added} />
            <StatPill variant="down" label="Disliked" value={disliked} />
            <StatPill variant="muted" label="Dismissed" value={dismissed} />
          </div>
          <Button 
            onClick={exportCrate} 
            variant="secondary" 
            className="shrink-0 transition-colors"
            disabled={added === 0 || isExporting}
          >
            {isExporting ? (
              <><Loader2 className="w-4 h-4 mr-2 animate-spin" /> Exporting...</>
            ) : (
              <><FolderOutput className="w-4 h-4 mr-2" /> Export to Crate ({added})</>
            )}
          </Button>
        </PageHeaderGroup>
      </PageHeader>
      
      <div className="px-8 max-w-5xl mx-auto w-full space-y-6">
        <Collapsible open={isFilterOpen} onOpenChange={setIsFilterOpen} className="bg-card border border-border/50 rounded-lg shadow-sm">
          <CollapsibleTrigger asChild>
            <Button variant="ghost" className="w-full flex justify-between items-center p-4 h-auto hover:bg-muted/50 rounded-lg">
                <div className="flex items-center gap-2 text-foreground font-medium">
                    <Filter className="h-4 w-4 text-muted-foreground" /> Filters
                    {(artistsFilter.length > 0 || selectorsFilter.length > 0 || genresFilter.length > 0) && (
                        <div className="ml-2 flex items-center justify-center w-5 h-5 rounded-full bg-primary text-primary-foreground text-[10px] font-bold">
                            {artistsFilter.length + selectorsFilter.length + genresFilter.length}
                        </div>
                    )}
                </div>
                <ChevronDown className={cn("h-4 w-4 text-muted-foreground transition-transform", isFilterOpen ? "rotate-180" : "")} />
            </Button>
          </CollapsibleTrigger>
          <CollapsibleContent className="data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down overflow-hidden">
            <div className="p-4 pt-0 border-t border-border/50">
              <FilterBar onFilterChange={handleFilterChange} className="border-none shadow-none p-0 bg-transparent" />
            </div>
          </CollapsibleContent>
        </Collapsible>

        <div className="flex flex-col gap-3">
          {queue.map((item, index) => {
            const decision = decisions[item.id];
            const isFadingOut = isExporting && decision !== undefined;
            return (
              <div 
                key={item.id} 
                className={cn(
                  "transition-all duration-700 ease-in-out origin-top",
                  isFadingOut ? "opacity-0 scale-95 h-0 mb-[-12px] overflow-hidden" : "opacity-100 h-auto"
                )}
              >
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

        {hasMore && (
          <div className="mt-6 flex justify-center">
              <Button 
                  variant="outline" 
                  className="w-full max-w-sm" 
                  onClick={() => fetchMore(queue.length)}
                  disabled={loadingMore}
              >
                  {loadingMore ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading...</> : "Load More Recommendations"}
              </Button>
          </div>
        )}
        {!hasMore && queue.length > 0 && (
            <div className="mt-8 text-center text-sm text-muted-foreground">
                You've reached the end of the queue.
            </div>
        )}
      </div>
    </div>
  );
}

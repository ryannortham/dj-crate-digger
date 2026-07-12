import React, { useEffect, useState, useCallback } from "react";
import { History, ChevronLeft, ChevronRight, Filter, ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackCard, TrackItem } from "@/components/ui/track-card";
import { FilterBar } from "@/components/ui/filter-bar";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PageHeader, PageHeaderTitle, PageHeaderDescription } from "@/components/ui/page-header";
import { apiUrl } from "@/lib/api";

export function ReviewedView() {
  const [queue, setQueue] = useState<TrackItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [decisions, setDecisions] = useState<Record<number, number | undefined>>({});
  
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(50);
  const [isFilterOpen, setIsFilterOpen] = useState(false);
  
  // Filters
  const [artistsFilter, setArtistsFilter] = useState<string[]>([]);
  const [selectorsFilter, setSelectorsFilter] = useState<string[]>([]);
  const [genresFilter, setGenresFilter] = useState<string[]>([]);

  useEffect(() => {
    // This effect synchronizes the reviewed list with pagination and filter state.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLoading(true);
    
    const params = new URLSearchParams({
        skip: (page * pageSize).toString(),
        limit: pageSize.toString()
    });
    artistsFilter.forEach(a => params.append("artists", a));
    selectorsFilter.forEach(s => params.append("selectors", s));
    genresFilter.forEach(g => params.append("genres", g));
    
    fetch(apiUrl(`/api/v1/reviewed?${params.toString()}`))
      .then((res) => res.json())
      .then((data) => {
        if (data && data.tracks) {
            setQueue(data.tracks);
        }
        setLoading(false);
      })
      .catch((err) => {
        console.error("Error fetching reviewed tracks:", err);
        setLoading(false);
      });
  }, [page, pageSize, artistsFilter, selectorsFilter, genresFilter]);

  const handleFilterChange = (artists: string[], selectors: string[], genres: string[]) => {
      setArtistsFilter(artists);
      setSelectorsFilter(selectors);
      setGenresFilter(genres);
      setPage(0); // Reset pagination on filter change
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

  if (loading && queue.length === 0) {
    return <div className="p-8 text-center text-muted-foreground animate-pulse">Loading history...</div>;
  }

  if (queue.length === 0) {
    return (
        <div className="p-8 text-center flex flex-col items-center justify-center h-[70vh]">
            <div className="w-16 h-16 bg-muted/30 rounded-full flex items-center justify-center mb-4">
              <History className="w-8 h-8 text-muted-foreground" />
            </div>
            <h2 className="text-2xl font-semibold tracking-tight mb-2 text-foreground">No History</h2>
            <p className="text-muted-foreground">You haven't reviewed any tracks yet.</p>
        </div>
    );
  }

  return (
    <div className="pb-24">
      <PageHeader>
        <div>
          <PageHeaderTitle>Reviewed</PageHeaderTitle>
          <PageHeaderDescription>History of tracks you've evaluated.</PageHeaderDescription>
        </div>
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
                <ChevronDown className={`h-4 w-4 text-muted-foreground transition-transform ${isFilterOpen ? "rotate-180" : ""}`} />
            </Button>
          </CollapsibleTrigger>
          <CollapsibleContent className="data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down overflow-hidden">
            <div className="p-4 pt-0 border-t border-border/50">
              <FilterBar onFilterChange={handleFilterChange} className="border-none shadow-none p-0 bg-transparent" />
            </div>
          </CollapsibleContent>
        </Collapsible>

        <div className="grid gap-3">
          {queue.map((item, index) => {
            const decision = item.id in decisions ? decisions[item.id] : item.previous_decision;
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
        <div className="flex items-center justify-between mt-8 border-t border-border/50 pt-6">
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
    </div>
  );
}

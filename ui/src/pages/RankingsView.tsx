import React, { useEffect, useState, useMemo, Component, ErrorInfo, ReactNode } from "react";
import { Plus, Search, Ban, Minus, ArrowUpCircle, Flame, ThumbsUp, ThumbsDown } from "lucide-react";
import { PageHeader, PageHeaderTitle, PageHeaderDescription } from "@/components/ui/page-header";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { ScoreMeter } from "@/components/ui/score-meter";
import { ChipLink } from "@/components/ui/chip-link";

class ErrorBoundary extends Component<{children: ReactNode}, {hasError: boolean, error: Error | null}> {
  constructor(props: {children: ReactNode}) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error("ErrorBoundary caught an error", error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="p-8 text-red-500 bg-red-50 rounded-md m-8">
          <h1 className="text-xl font-bold">Something went wrong.</h1>
          <pre className="mt-4 p-4 bg-black/10 rounded overflow-auto">{this.state.error?.toString()}</pre>
        </div>
      );
    }
    return this.props.children;
  }
}

type InfluenceType = "banned" | "suppressed" | "neutral" | "boosted" | "max";

interface RankingEntry {
  name: string;
  canonical_name: string;
  url: string | null;
  image_url: string | null;
  system_score: number;
  influence: InfluenceType;
}

interface RankingsData {
  artists: RankingEntry[];
  selectors: RankingEntry[];
}

function RankingsViewInner() {
  const [data, setData] = useState<RankingsData>({ artists: [], selectors: [] });
  const [loading, setLoading] = useState(true);
  const [newSelectorName, setNewSelectorName] = useState("");
  const [isAddingSelector, setIsAddingSelector] = useState(false);

  useEffect(() => {
    fetchRankings(true);
  }, []);

  const fetchRankings = async (isInitial = false) => {
    try {
      const response = await fetch("/api/v1/rankings");
      const json = await response.json();
      
      setData((prev) => {
        if (isInitial || prev.artists.length === 0) {
          return json;
        }
        
        const sortPreservingOrder = (newArr: RankingEntry[], oldArr: RankingEntry[]) => {
          const orderMap = new Map(oldArr.map((item, i) => [item.canonical_name, i]));
          return [...newArr].sort((a, b) => {
            const indexA = orderMap.has(a.canonical_name) ? orderMap.get(a.canonical_name)! : -1;
            const indexB = orderMap.has(b.canonical_name) ? orderMap.get(b.canonical_name)! : -1;
            return indexA - indexB;
          });
        };

        return {
          artists: sortPreservingOrder(json.artists, prev.artists),
          selectors: sortPreservingOrder(json.selectors, prev.selectors),
        };
      });
    } catch (err) {
      console.error("Failed to fetch rankings", err);
    } finally {
      setLoading(false);
    }
  };

  const updateInfluence = async (
    canonical_name: string,
    isSelector: boolean,
    influence: InfluenceType
  ) => {
    if (!influence) return;

    // We don't optimistically update here because computing the new score exactly requires
    // the backend math. Instead we fire the PUT and immediately refresh.
    
    // First, visual optimistic update of JUST the button state to feel fast
    const category = isSelector ? "selectors" : "artists";
    setData((prev) => {
      const newData = { ...prev };
      const index = newData[category].findIndex(e => e.canonical_name === canonical_name);
      if (index >= 0) {
        newData[category][index] = { ...newData[category][index], influence };
      }
      return newData;
    });

    const payload = {
      is_selector: isSelector,
      influence: influence,
    };

    try {
      await fetch(`/api/v1/rankings/${encodeURIComponent(canonical_name)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      
      // Now re-fetch to get the newly calculated system_score
      fetchRankings();
    } catch (err) {
      console.error("Failed to update influence", err);
    }
  };

  const handleAddSelector = async () => {
    if (!newSelectorName.trim()) return;
    
    const display_name = newSelectorName.trim();
    const canonical_name = display_name.toLowerCase()
      .replace(/['’]/g, '')
      .replace(/[^a-z0-9]+/g, ' ')
      .trim();

    const payload = {
      is_selector: true,
      influence: "neutral",
      display_name: display_name,
    };

    try {
      await fetch(`/api/v1/rankings/${encodeURIComponent(canonical_name)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setNewSelectorName("");
      setIsAddingSelector(false);
      fetchRankings();
    } catch (err) {
      console.error("Failed to add selector", err);
    }
  };

function RankingTable({ 
  entries = [], 
  isSelector, 
  updateInfluence 
}: { 
  entries: RankingEntry[], 
  isSelector: boolean,
  updateInfluence: (id: string, sel: boolean, inf: InfluenceType) => void
}) {
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);
  const itemsPerPage = 50;

  const filteredEntries = useMemo(() => {
    if (!entries) return [];
    if (!searchQuery) return entries;
    const lowerQuery = searchQuery.toLowerCase();
    return entries.filter(e => (e.name || "").toLowerCase().includes(lowerQuery));
  }, [entries, searchQuery]);

  const totalPages = Math.ceil(filteredEntries.length / itemsPerPage);
  const paginatedEntries = filteredEntries.slice((page - 1) * itemsPerPage, page * itemsPerPage);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-4">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
          <Input
            type="search"
            placeholder="Search by name..."
            className="pl-8"
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setPage(1);
            }}
          />
        </div>
      </div>

        <div className="rounded-md border border-border/50 bg-card text-card-foreground">
          <div className="grid grid-cols-[2fr_1fr_2fr] p-4 text-sm font-medium border-b border-border/50 bg-muted/30">
            <div>Name</div>
            <div>Score</div>
            <div className="text-right pr-2">Influence Override</div>
          </div>
          <div className="divide-y divide-border/50">
            {paginatedEntries.length === 0 ? (
              <div className="p-8 text-center text-muted-foreground">No entries found</div>
            ) : (
              paginatedEntries.map((entry) => (
                <div key={entry.canonical_name} className="grid grid-cols-[2fr_1fr_2fr] items-center p-3 text-sm hover:bg-muted/50 transition-colors">
                  <div className="pr-4">
                    <ChipLink
                      href={entry.url || `https://listen.tidal.com/search/artists?q=${encodeURIComponent(entry.name)}`}
                      avatar={entry.image_url}
                    >
                      {entry.name}
                    </ChipLink>
                  </div>
                  
                  <div>
                    <ScoreMeter score={entry.system_score} />
                  </div>

                  <div className="flex justify-end">
                    <ToggleGroup 
                      type="single" 
                      value={entry.influence} 
                      onValueChange={(val) => {
                        if (val) updateInfluence(entry.canonical_name, isSelector, val as InfluenceType);
                      }}
                      className="justify-end"
                      size="sm"
                    >
                      <ToggleGroupItem value="banned" aria-label="Banned" title="Banned" variant="down">
                        <Ban className="h-4 w-4" />
                      </ToggleGroupItem>
                      <ToggleGroupItem value="suppressed" aria-label="Suppressed" title="Suppressed" variant="down">
                        <ThumbsDown className="h-4 w-4" />
                      </ToggleGroupItem>
                      <ToggleGroupItem value="neutral" aria-label="Neutral" title="Neutral" variant="default">
                        <Minus className="h-4 w-4" />
                      </ToggleGroupItem>
                      <ToggleGroupItem value="boosted" aria-label="Boosted" title="Boosted" variant="save">
                        <ThumbsUp className="h-4 w-4" />
                      </ToggleGroupItem>
                      <ToggleGroupItem value="max" aria-label="Max" title="Max Priority" variant="save">
                        <Flame className="h-4 w-4" />
                      </ToggleGroupItem>
                    </ToggleGroup>
                  </div>
                </div>
              ))
            )}
          </div>
          
          {totalPages > 1 && (
            <div className="flex items-center justify-between p-4 border-t border-border/50 text-sm text-muted-foreground">
              <div>
                Showing {((page - 1) * itemsPerPage) + 1} to {Math.min(page * itemsPerPage, filteredEntries.length)} of {filteredEntries.length}
              </div>
              <div className="flex items-center gap-2">
                <Button 
                  variant="outline" 
                  size="sm" 
                  disabled={page === 1}
                  onClick={() => setPage(p => Math.max(1, p - 1))}
                >
                  Previous
                </Button>
                <div className="px-2 font-medium text-foreground">
                  {page} / {totalPages}
                </div>
                <Button 
                  variant="outline" 
                  size="sm" 
                  disabled={page === totalPages}
                  onClick={() => setPage(p => Math.min(totalPages, p + 1))}
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="pb-24">
      <PageHeader>
        <div>
          <PageHeaderTitle>Rankings &amp; Overrides</PageHeaderTitle>
          <PageHeaderDescription>Influence search priority and curation scoring</PageHeaderDescription>
        </div>
      </PageHeader>

      <div className="px-8 max-w-5xl mx-auto w-full space-y-6">
        {loading ? (
          <div className="flex justify-center p-12 text-muted-foreground">Loading...</div>
        ) : (
          <Tabs defaultValue="selectors" className="w-full">
            <div className="flex items-center justify-between mb-4">
              <TabsList>
                <TabsTrigger value="selectors">Selectors (DJs)</TabsTrigger>
                <TabsTrigger value="artists">Artists (Producers)</TabsTrigger>
              </TabsList>

              {isAddingSelector ? (
                <div className="flex items-center gap-2">
                  <Input 
                    placeholder="Selector Name..." 
                    className="h-8 w-48"
                    value={newSelectorName}
                    onChange={(e) => setNewSelectorName(e.target.value)}
                    autoFocus
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleAddSelector();
                      if (e.key === 'Escape') setIsAddingSelector(false);
                    }}
                  />
                  <Button size="sm" className="h-8" onClick={handleAddSelector}>Save</Button>
                  <Button size="sm" variant="ghost" className="h-8" onClick={() => setIsAddingSelector(false)}>Cancel</Button>
                </div>
              ) : (
                <TabsContent value="selectors" className="m-0 border-0 p-0">
                  <Button size="sm" variant="outline" className="h-8" onClick={() => setIsAddingSelector(true)}>
                    <Plus className="h-4 w-4 mr-2" /> Add Selector
                  </Button>
                </TabsContent>
              )}
            </div>

            <TabsContent value="selectors" className="mt-0">
              <RankingTable entries={data.selectors} isSelector={true} updateInfluence={updateInfluence} />
            </TabsContent>

            <TabsContent value="artists" className="mt-0">
              <RankingTable entries={data.artists} isSelector={false} updateInfluence={updateInfluence} />
            </TabsContent>
          </Tabs>
        )}
      </div>
    </div>
  );
}

export function RankingsView() {
  return (
    <ErrorBoundary>
      <RankingsViewInner />
    </ErrorBoundary>
  );
}

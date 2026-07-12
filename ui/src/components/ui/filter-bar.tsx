import React, { useEffect, useState, useMemo } from "react";
import { Search, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { TrackItem } from "./track-card";

interface FilterBarProps {
  tracks?: TrackItem[]; // Kept for backwards compatibility but unused
  onFilterChange: (artists: string[], selectors: string[], genres: string[]) => void;
  className?: string;
}

type Facet = { name: string; count: number };

type FacetResponse = {
  artists?: Facet[];
  selectors?: Facet[];
  genres?: Facet[];
};

const HighlightText = ({ text, highlight }: { text: string; highlight: string }) => {
  if (!highlight.trim()) {
    return <span>{text}</span>;
  }
  const regex = new RegExp(`(${highlight})`, "gi");
  const parts = text.split(regex);
  return (
    <span>
      {parts.map((part, i) => 
        regex.test(part) ? (
          <span key={i} className="bg-primary/30 text-foreground rounded-[2px]">{part}</span>
        ) : (
          <span key={i}>{part}</span>
        )
      )}
    </span>
  );
};

export function FilterBar({ onFilterChange, className = "" }: FilterBarProps) {
  const [globalArtists, setGlobalArtists] = useState<Facet[]>([]);
  const [globalSelectors, setGlobalSelectors] = useState<Facet[]>([]);
  const [globalGenres, setGlobalGenres] = useState<Facet[]>([]);
  
  const [activeArtists, setActiveArtists] = useState<string[]>([]);
  const [activeSelectors, setActiveSelectors] = useState<string[]>([]);
  const [activeGenres, setActiveGenres] = useState<string[]>([]);
  
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    fetch("http://localhost:8000/api/v1/metadata/artists")
      .then(res => res.json() as Promise<FacetResponse>)
      .then(data => { if(data.artists) setGlobalArtists([...data.artists].sort((a, b) => a.name.localeCompare(b.name))); })
      .catch(console.error);

    fetch("http://localhost:8000/api/v1/metadata/selectors")
      .then(res => res.json() as Promise<FacetResponse>)
      .then(data => { if(data.selectors) setGlobalSelectors([...data.selectors].sort((a, b) => a.name.localeCompare(b.name))); })
      .catch(console.error);

    fetch("http://localhost:8000/api/v1/metadata/genres")
      .then(res => res.json() as Promise<FacetResponse>)
      .then(data => { if(data.genres) setGlobalGenres([...data.genres].sort((a, b) => a.name.localeCompare(b.name))); })
      .catch(console.error);
  }, []);

  const { availableArtists, availableSelectors, availableGenres } = useMemo(() => {
      const q = searchQuery.toLowerCase();
      return {
          availableArtists: globalArtists.filter(a => a.name.toLowerCase().includes(q) || activeArtists.includes(a.name)),
          availableSelectors: globalSelectors.filter(s => s.name.toLowerCase().includes(q) || activeSelectors.includes(s.name)),
          availableGenres: globalGenres.filter(g => g.name.toLowerCase().includes(q) || activeGenres.includes(g.name)),
      };
  }, [globalArtists, globalSelectors, globalGenres, searchQuery, activeArtists, activeSelectors, activeGenres]);

  // Sync state upward when filters change
  useEffect(() => {
    const timeoutId = setTimeout(() => {
      onFilterChange(activeArtists, activeSelectors, activeGenres);
    }, 150);
    return () => clearTimeout(timeoutId);
  }, [activeArtists, activeSelectors, activeGenres, onFilterChange]);

  const handleClear = () => {
      setActiveArtists([]);
      setActiveSelectors([]);
      setActiveGenres([]);
  };

  const toggleArtist = (name: string) => {
      if(activeArtists.includes(name)) {
          setActiveArtists(activeArtists.filter(a => a !== name));
      } else {
          setActiveArtists([...activeArtists, name]);
      }
  };

  const toggleSelector = (name: string) => {
      if(activeSelectors.includes(name)) {
          setActiveSelectors(activeSelectors.filter(s => s !== name));
      } else {
          setActiveSelectors([...activeSelectors, name]);
      }
  };
  
  const toggleGenre = (genre: string) => {
      if(activeGenres.includes(genre)) {
          setActiveGenres(activeGenres.filter(g => g !== genre));
      } else {
          setActiveGenres([...activeGenres, genre]);
      }
  };

  return (
    <div className={`space-y-6 ${className}`}>
        
        {/* Search & Actions */}
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
           <div className="relative w-full max-w-sm">
             <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
             <input 
               type="text" 
               placeholder="Find artists, selectors, or genres..."
               value={searchQuery}
               onChange={(e) => setSearchQuery(e.target.value)}
               className="flex h-9 w-full rounded-md border border-input bg-background pl-9 pr-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
             />
           </div>

           {(activeArtists.length > 0 || activeSelectors.length > 0 || activeGenres.length > 0) && (
               <Button variant="ghost" size="sm" onClick={handleClear} className="h-9 text-muted-foreground hover:text-foreground shrink-0">
                  <X className="w-4 h-4 mr-2" /> Clear Filters
               </Button>
           )}
        </div>

      {/* Genres Filter */}
      {availableGenres.length > 0 && (
          <div className="space-y-2">
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block">Genres</label>
              <div className="flex flex-wrap gap-2">
                  {availableGenres.map(g => (
                      <Badge 
                          key={g.name} 
                          variant={activeGenres.includes(g.name) ? "default" : "outline"} 
                          className="px-2 py-0.5 text-xs font-normal cursor-pointer transition-colors"
                          onClick={() => toggleGenre(g.name)}
                      >
                          <HighlightText text={g.name} highlight={searchQuery} /> <span className="opacity-50 ml-1 text-[10px]">({g.count})</span>
                      </Badge>
                  ))}
              </div>
          </div>
      )}

      {/* Artists Filter */}
      {availableArtists.length > 0 && (
          <div className="space-y-2">
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block">Artists</label>
              <div className="flex flex-wrap gap-2">
                  {availableArtists.map(a => (
                      <Badge 
                          key={a.name} 
                          variant={activeArtists.includes(a.name) ? "default" : "outline"} 
                          className="px-2 py-0.5 text-xs font-normal cursor-pointer transition-colors"
                          onClick={() => toggleArtist(a.name)}
                      >
                          <HighlightText text={a.name} highlight={searchQuery} /> <span className="opacity-50 ml-1 text-[10px]">({a.count})</span>
                      </Badge>
                  ))}
              </div>
          </div>
      )}
      
      {/* Selectors Filter */}
      {availableSelectors.length > 0 && (
          <div className="space-y-2">
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider block">Played By</label>
              <div className="flex flex-wrap gap-2">
                  {availableSelectors.map(s => (
                      <Badge 
                          key={s.name} 
                          variant={activeSelectors.includes(s.name) ? "default" : "outline"} 
                          className="px-2 py-0.5 text-xs font-normal cursor-pointer transition-colors"
                          onClick={() => toggleSelector(s.name)}
                      >
                          <HighlightText text={s.name} highlight={searchQuery} /> <span className="opacity-50 ml-1 text-[10px]">({s.count})</span>
                      </Badge>
                  ))}
              </div>
          </div>
      )}
    </div>
  );
}

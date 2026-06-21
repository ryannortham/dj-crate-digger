import React, { useEffect, useState } from "react";
import { Search, Filter, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";

interface FilterBarProps {
  onFilterChange: (artist: string, selectors: string[], genres: string[]) => void;
  className?: string;
}

export function FilterBar({ onFilterChange, className = "" }: FilterBarProps) {
  const [availableSelectors, setAvailableSelectors] = useState<{name: string, count: number}[]>([]);
  const [availableGenres, setAvailableGenres] = useState<{name: string, count: number}[]>([]);
  
  const [artistValue, setArtistValue] = useState("");
  const [selectorInput, setSelectorInput] = useState("");
  const [activeSelectors, setActiveSelectors] = useState<string[]>([]);
  const [activeGenres, setActiveGenres] = useState<string[]>([]);
  
  useEffect(() => {
    fetch("http://localhost:8000/api/v1/metadata/selectors")
      .then(res => res.json())
      .then(data => {
         if(data.selectors) {
             setAvailableSelectors(data.selectors);
         }
      })
      .catch(err => console.error("Error fetching selectors:", err));

    fetch("http://localhost:8000/api/v1/metadata/genres")
      .then(res => res.json())
      .then(data => {
         if(data.genres) {
             setAvailableGenres(data.genres);
         }
      })
      .catch(err => console.error("Error fetching genres:", err));
  }, []);

  useEffect(() => {
    const timeoutId = setTimeout(() => {
      onFilterChange(artistValue, activeSelectors, activeGenres);
    }, 300);
    return () => clearTimeout(timeoutId);
  }, [artistValue, activeSelectors, activeGenres, onFilterChange]);

  const handleClear = () => {
      setArtistValue("");
      setActiveSelectors([]);
      setActiveGenres([]);
      onFilterChange("", [], []);
  };

  const addSelector = (name: string) => {
      if(name && !activeSelectors.includes(name)) {
          setActiveSelectors([...activeSelectors, name]);
          setSelectorInput("");
      }
  };
  
  const removeSelector = (name: string) => {
      setActiveSelectors(activeSelectors.filter(s => s !== name));
  };
  
  const toggleGenre = (genre: string) => {
      if(activeGenres.includes(genre)) {
          setActiveGenres(activeGenres.filter(g => g !== genre));
      } else {
          setActiveGenres([...activeGenres, genre]);
      }
  };

  return (
    <div className={`bg-card border border-border p-4 rounded-lg space-y-4 shadow-sm ${className}`}>
      <div className="flex flex-col md:flex-row gap-4">
        
        {/* Artist Filter */}
        <div className="flex-1 space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">Artist</label>
          <div className="relative">
            <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
            <input 
              type="text" 
              placeholder="Search by artist name..."
              value={artistValue}
              onChange={(e) => setArtistValue(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-background pl-9 pr-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            />
          </div>
        </div>

        {/* Selectors Filter */}
        <div className="flex-1 space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">Selectors</label>
          <div className="flex gap-2">
            <input 
              type="text" 
              placeholder="DJ name..."
              value={selectorInput}
              onChange={(e) => setSelectorInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && addSelector(selectorInput)}
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            />
            <Button variant="secondary" size="sm" onClick={() => addSelector(selectorInput)}>Add</Button>
          </div>
        </div>
        
        {/* Actions */}
        <div className="flex items-end gap-2 md:pb-[2px]">
           {(artistValue || activeSelectors.length > 0 || activeGenres.length > 0) && (
               <Button variant="ghost" size="sm" onClick={handleClear} className="h-9 text-muted-foreground hover:text-foreground">
                  <X className="w-4 h-4 mr-2" /> Clear Filters
               </Button>
           )}
        </div>
      </div>
      
      {/* Genres Filter (Pills) */}
      {availableGenres.length > 0 && (
          <div className="pt-2 border-t border-border/50">
              <div className="flex flex-wrap gap-2">
                  {availableGenres.slice(0, 15).map(g => (
                      <Badge 
                          key={g.name} 
                          variant={activeGenres.includes(g.name) ? "default" : "outline"} 
                          className="px-2 py-0.5 text-xs font-normal cursor-pointer transition-colors"
                          onClick={() => toggleGenre(g.name)}
                      >
                          {g.name} <span className="opacity-50 ml-1 text-[10px]">({g.count})</span>
                      </Badge>
                  ))}
              </div>
          </div>
      )}

      {/* Active Selectors Tags */}
      {activeSelectors.length > 0 && (
          <div className="flex flex-wrap gap-2 pt-2 border-t border-border/50">
              {activeSelectors.map(s => (
                  <Badge key={s} variant="secondary" className="px-2 py-0.5 text-xs font-normal cursor-pointer hover:bg-destructive hover:text-destructive-foreground transition-colors" onClick={() => removeSelector(s)}>
                      {s} &times;
                  </Badge>
              ))}
          </div>
      )}
      
      {/* Suggestions */}
      {activeSelectors.length === 0 && availableSelectors.length > 0 && (
          <div className="pt-2 border-t border-border/50">
              <p className="text-[10px] text-muted-foreground mb-1.5">Suggested Selectors:</p>
              <div className="flex flex-wrap gap-1.5">
                  {availableSelectors.slice(0, 8).map(s => (
                      <Badge 
                          key={s.name} 
                          variant="outline" 
                          className="px-1.5 py-0 text-[10px] cursor-pointer hover:bg-primary hover:text-primary-foreground"
                          onClick={() => addSelector(s.name)}
                      >
                          {s.name}
                      </Badge>
                  ))}
              </div>
          </div>
      )}
    </div>
  );
}

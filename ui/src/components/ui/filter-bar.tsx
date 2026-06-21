import React, { useEffect, useState, useMemo } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { TrackItem } from "./track-card";

interface FilterBarProps {
  tracks: TrackItem[];
  onFilterChange: (artists: string[], selectors: string[], genres: string[]) => void;
  className?: string;
}

export function FilterBar({ tracks, onFilterChange, className = "" }: FilterBarProps) {
  const [activeArtists, setActiveArtists] = useState<string[]>([]);
  const [activeSelectors, setActiveSelectors] = useState<string[]>([]);
  const [activeGenres, setActiveGenres] = useState<string[]>([]);
  
  // Calculate dynamic facets based on the currently loaded tracks
  const { availableArtists, availableSelectors, availableGenres } = useMemo(() => {
      const artistsMap = new Map<string, number>();
      const selectorsMap = new Map<string, number>();
      const genresMap = new Map<string, number>();

      tracks.forEach(track => {
          // Count artists
          const a = track.artist;
          artistsMap.set(a, (artistsMap.get(a) || 0) + 1);

          // Count genres
          if (track.genre) {
              genresMap.set(track.genre, (genresMap.get(track.genre) || 0) + 1);
          }

          // Count selectors (unique per track)
          const seenSelectorsForTrack = new Set<string>();
          track.parsed_tracklists?.forEach(tl => {
              tl.selectors?.forEach(s => {
                  if (!seenSelectorsForTrack.has(s.name)) {
                      seenSelectorsForTrack.add(s.name);
                      selectorsMap.set(s.name, (selectorsMap.get(s.name) || 0) + 1);
                  }
              });
          });
      });

      return {
          availableArtists: Array.from(artistsMap.entries())
            .map(([name, count]) => ({ name, count }))
            .sort((a, b) => a.name.localeCompare(b.name)),
          availableSelectors: Array.from(selectorsMap.entries())
            .map(([name, count]) => ({ name, count }))
            .sort((a, b) => a.name.localeCompare(b.name)),
          availableGenres: Array.from(genresMap.entries())
            .map(([name, count]) => ({ name, count }))
            .sort((a, b) => a.name.localeCompare(b.name)),
      };
  }, [tracks]);

  // Sync state upward when filters change
  useEffect(() => {
    // Only notify parent if there's actually a change to avoid infinite loops, but we'll trust the parent's debounce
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
        
        {/* Actions */}
        <div className="flex items-center justify-between">
           <span className="text-sm text-muted-foreground">Filter {tracks.length} tracks by selecting traits below.</span>
           {(activeArtists.length > 0 || activeSelectors.length > 0 || activeGenres.length > 0) && (
               <Button variant="ghost" size="sm" onClick={handleClear} className="h-8 text-muted-foreground hover:text-foreground">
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
                          {g.name} <span className="opacity-50 ml-1 text-[10px]">({g.count})</span>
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
                          {a.name} <span className="opacity-50 ml-1 text-[10px]">({a.count})</span>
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
                          {s.name} <span className="opacity-50 ml-1 text-[10px]">({s.count})</span>
                      </Badge>
                  ))}
              </div>
          </div>
      )}
    </div>
  );
}

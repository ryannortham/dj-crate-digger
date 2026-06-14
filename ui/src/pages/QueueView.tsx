import React, { useEffect, useState } from "react";
import { Copy, ThumbsUp, ThumbsDown, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

interface ParsedEntity {
  name: string;
  url: string;
  image_url: string | null;
}

interface ParsedTracklist {
  selector: ParsedEntity;
  venue: string;
  date: string;
  url: string;
}

interface QueueItem {
  id: number;
  artist: string;
  title: string;
  score: number;
  reason?: string;
  tidal_url?: string;
  tidal_track_id?: string;
  album_art_url?: string;
  sets: number;
  tracklists: Array<{ title: string; url: string }>;
  parsed_artists: ParsedEntity[];
  parsed_tracklists: ParsedTracklist[];
}

export function QueueView() {
  const [queue, setQueue] = useState<QueueItem[]>([]);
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
    // Optimistic UI update
    setQueue((prev) => prev.filter((item) => item.id !== id));
    
    try {
      await fetch(`http://localhost:8000/api/v1/candidates/${id}/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ direction }),
      });
    } catch (err) {
      console.error("Feedback failed:", err);
      // Revert in a real app, ignoring for prototype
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
          <Card key={item.id} className="overflow-hidden border-border bg-[#1e1e1e]">
            <CardHeader className="p-4 border-b border-border flex flex-row items-center gap-4 bg-[#121212]">
               <div className="text-muted-foreground font-mono font-bold w-8 text-right">
                  #{index + 1}
               </div>
               
              {item.tidal_track_id ? (
                <div className="flex-1">
                  <iframe
                    src={`https://embed.tidal.com/tracks/${item.tidal_track_id}`}
                    width="100%"
                    height="120"
                    frameBorder="0"
                    allow="encrypted-media; fullscreen; clipboard-write https://embed.tidal.com; web-share"
                    sandbox="allow-same-origin allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox"
                    style={{ colorScheme: "light dark", border: "none" }}
                    title="TIDAL Embed Player"
                  ></iframe>
                </div>
              ) : (
                <div className="flex-1 flex items-center gap-4 py-2">
                    {item.album_art_url && <img src={item.album_art_url} alt="Album Art" className="w-16 h-16 rounded" />}
                    <div>
                        <CardTitle className="text-xl flex flex-wrap gap-2 items-center">
                            {item.parsed_artists && item.parsed_artists.length > 0 ? item.parsed_artists.map((pa, i) => (
                                <a key={i} href={pa.url} target="_blank" rel="noreferrer" className="text-primary hover:underline flex items-center gap-1">
                                    {pa.image_url && <img src={pa.image_url} alt="" className="w-5 h-5 rounded-full object-cover" />}
                                    {pa.name}
                                </a>
                            )) : item.artist}
                        </CardTitle>
                        <p className="text-lg text-muted-foreground">{item.title}</p>
                    </div>
                    {item.tidal_url && (
                        <a href={item.tidal_url} target="_blank" rel="noreferrer" className="text-primary hover:underline ml-auto">
                            Open in Tidal
                        </a>
                    )}
                </div>
              )}
            </CardHeader>
            <CardContent className="p-4 grid md:grid-cols-2 gap-4">
               <div>
                   <div className="flex items-center gap-2 mb-2">
                     <span className="text-sm text-muted-foreground uppercase font-semibold">Score:</span>
                     <Badge variant="secondary">{item.score.toFixed(1)}</Badge>
                     <span className="text-sm text-muted-foreground uppercase font-semibold ml-4">Sets:</span>
                     <Badge variant="outline">{item.sets}</Badge>
                   </div>
                   {item.reason && (
                       <div className="mt-2">
                           <span className="text-sm text-muted-foreground uppercase font-semibold">Reason:</span>
                           <p className="text-sm mt-1">{item.reason}</p>
                       </div>
                   )}
               </div>
               <div>
                  <span className="text-sm text-muted-foreground uppercase font-semibold">Selectors:</span>
                  <div className="mt-1 text-sm max-h-32 overflow-y-auto space-y-2">
                    {item.parsed_tracklists?.slice(0, 5).map((tl, i) => (
                        <div key={i} className="flex items-center gap-2 truncate">
                           <a href={tl.selector.url} target="_blank" rel="noreferrer" className="text-primary hover:underline font-semibold flex items-center gap-1">
                               {tl.selector.image_url && <img src={tl.selector.image_url} alt="" className="w-4 h-4 rounded-full object-cover" />}
                               {tl.selector.name}
                           </a>
                           {tl.venue && (
                               <>
                                   <span className="text-muted-foreground">@</span>
                                   <a href={tl.url} target="_blank" rel="noreferrer" className="hover:underline text-muted-foreground">
                                       {tl.venue}
                                   </a>
                               </>
                           )}
                           {!tl.venue && (
                               <a href={tl.url} target="_blank" rel="noreferrer" className="hover:underline text-muted-foreground ml-1">
                                   [Tracklist]
                               </a>
                           )}
                        </div>
                    ))}
                    {item.parsed_tracklists?.length > 5 && (
                        <div className="text-muted-foreground italic">+{item.parsed_tracklists.length - 5} more sets...</div>
                    )}
                  </div>
               </div>
            </CardContent>
            <CardFooter className="p-4 border-t border-border bg-[#121212] flex justify-end gap-3">
               <Button variant="outline" size="sm" onClick={() => handleFeedback(item.id, -1)} className="text-destructive hover:bg-destructive/10 hover:text-destructive">
                   <ThumbsDown className="mr-2 h-4 w-4" /> Nudge Down
               </Button>
               <Button variant="outline" size="sm" onClick={() => handleFeedback(item.id, 0)} className="text-muted-foreground hover:bg-accent">
                   <X className="mr-2 h-4 w-4" /> Dismiss
               </Button>
               <Button variant="default" size="sm" onClick={() => handleFeedback(item.id, 1)} className="bg-primary hover:bg-primary/80">
                   <ThumbsUp className="mr-2 h-4 w-4" /> Nudge Up
               </Button>
            </CardFooter>
          </Card>
        ))}
      </div>
    </div>
  );
}

import React, { useState } from "react";
import { ThumbsUp, ThumbsDown, ChevronDown, ChevronUp, CheckCircle2, Music } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { ScoreMeter } from "@/components/ui/score-meter";

export interface ParsedEntity {
  name: string;
  url: string;
  image_url: string | null;
}

export interface ParsedTracklist {
  selectors: ParsedEntity[];
  venue: string;
  date: string;
  url: string;
}

export interface TrackItem {
  id: number;
  artist: string;
  title: string;
  score: number;
  base_score?: number;
  days_since_eval?: number;
  reason?: string;
  tidal_url?: string;
  tidal_track_id?: string;
  album_art_url?: string;
  sets: number;
  parsed_artists: ParsedEntity[];
  parsed_tracklists: ParsedTracklist[];
  decision?: string | number;
}

interface TrackCardProps {
  item: TrackItem;
  index: number;
  readOnly?: boolean;
  decision?: number;
  onFeedback?: (id: number, direction: number | undefined) => void;
}

export function TrackCard({ item, index, readOnly = false, decision, onFeedback }: TrackCardProps) {
  const [showSets, setShowSets] = useState(false);

  const isSaved = decision === 1;
  const isDismissedOrDown = decision === 0 || decision === -1;
  const isDecided = decision !== undefined;

  const uniqueSelectorsMap = new Map<string, ParsedEntity>();
  item.parsed_tracklists?.forEach(tl => {
      tl.selectors?.forEach(selector => {
          if (!uniqueSelectorsMap.has(selector.name)) {
              uniqueSelectorsMap.set(selector.name, selector);
          }
      });
  });
  const uniqueSelectors = Array.from(uniqueSelectorsMap.values());

  return (
    <Card 
      className={`border-border bg-card hover:border-border/80 transition-all duration-300 shadow-sm rounded-xl ${
        isSaved ? "border-l-4 border-l-[hsl(var(--decision-save))] hover:border-l-[hsl(var(--decision-save))]" : 
        isDismissedOrDown ? "border-l-4 border-l-[hsl(var(--decision-down))] hover:border-l-[hsl(var(--decision-down))]" : "border-l-4 border-l-transparent hover:border-l-transparent"
      }`}
      data-decision={isDecided ? decision : undefined}
    >
      <div className="flex flex-col p-3 gap-2">
        
        {/* Top Section */}
        <div className="flex items-center justify-between gap-4">
            <div className="w-[120px] flex items-center shrink-0">
                <span className="tabular-nums text-sm font-semibold text-muted-foreground bg-muted/50 px-2 py-0 rounded-full">
                    #{index + 1}
                </span>
            </div>
            
            <div className="flex-1 flex justify-center min-w-0">
                <ScoreMeter score={item.score} baseScore={item.base_score} daysSinceEval={item.days_since_eval} className="scale-90 sm:scale-100 origin-center" />
            </div>

            <div className="w-[120px] flex items-center justify-end shrink-0">
              {!readOnly && onFeedback && (
                <ToggleGroup 
                    type="single" 
                    value={decision !== undefined ? String(decision) : ""}
                    onValueChange={(val) => {
                        onFeedback(item.id, val ? Number(val) : undefined)
                    }}
                >
                  <ToggleGroupItem value="-1" aria-label="Down" variant="down" className="h-8 px-2.5 relative group">
                     <ThumbsDown className="h-4 w-4" />
                     {/* Custom Tooltip */}
                     <span className="pointer-events-none absolute -top-10 left-1/2 -translate-x-1/2 whitespace-nowrap rounded bg-foreground px-2.5 py-1 text-xs font-semibold text-background opacity-0 shadow-md transition-all duration-100 group-hover:opacity-100 group-hover:-translate-y-1">
                        Dislike
                     </span>
                  </ToggleGroupItem>
                  <ToggleGroupItem value="1" aria-label="Save" variant="save" className="h-8 px-2.5 relative group">
                     <ThumbsUp className="h-4 w-4" />
                     {/* Custom Tooltip */}
                     <span className="pointer-events-none absolute -top-10 left-1/2 -translate-x-1/2 whitespace-nowrap rounded bg-foreground px-2.5 py-1 text-xs font-semibold text-background opacity-0 shadow-md transition-all duration-100 group-hover:opacity-100 group-hover:-translate-y-1">
                        Add to crate
                     </span>
                  </ToggleGroupItem>
                </ToggleGroup>
              )}
              {readOnly && isSaved && (
                 <div className="flex items-center text-[hsl(var(--decision-save))] text-sm font-medium">
                     <CheckCircle2 className="w-5 h-5 mr-1" /> Saved
                 </div>
              )}
            </div>
        </div>

        {/* Middle Panel (Real Tidal Embed or Simulated) */}
            {item.tidal_track_id ? (
                <div className="w-full rounded-md overflow-hidden bg-black/10">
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
                <div 
                    className="w-full h-[120px] bg-[#000000] rounded-[12px] border border-[rgba(255,255,255,0.1)] flex items-center relative overflow-hidden text-white group"
                    style={{ fontFamily: "'Square Sans Text VF', 'Square Sans Text', Helvetica, Arial, sans-serif" }}
                >
                    {/* Tidal Logo Top Right */}
                    <div className="absolute top-[8px] right-[16px] text-[rgba(255,255,255,0.7)]">
                        <svg viewBox="0 0 69 9" className="w-[69px] h-[9px] fill-current">
                            <path d="M9.13281 6.75L6.84961 9L4.56641 6.75L6.84961 4.5L9.13281 6.75ZM27.3975 2.625H25.1064V8.81641H23.335V2.625H21.0449V1.12988H27.3975V2.625ZM34.4785 8.81641H32.6973V1.12988H34.4785V8.81641ZM43.2959 1.12988C45.4253 1.12992 47.5439 2.24075 47.5439 4.95215C47.5439 7.50785 45.4674 8.81637 43.4014 8.81641H40.4092V1.12988H43.2959ZM59.3896 8.81641H57.4316L56.8613 7.2998H53.5732L52.998 8.81641H51.0928L54.3369 1.12988H56.1768L59.3896 8.81641ZM65.9189 7.2998H69V8.81641H64.1367V1.12988H65.9189V7.2998ZM42.1387 7.31055H43.2432C44.7295 7.31054 45.7207 6.39585 45.7207 4.94141C45.7206 3.55989 44.7188 2.625 43.2852 2.625H42.1387V7.31055ZM54.0498 5.93457H56.3896L55.2256 2.92773L54.0498 5.93457ZM4.56641 2.25L2.2832 4.5L0 2.25L2.2832 0L4.56641 2.25ZM9.13281 2.24902L6.84961 4.5L4.56641 2.24902L6.84961 0L9.13281 2.24902ZM13.6982 2.25L11.416 4.5L9.13281 2.25L11.416 0L13.6982 2.25Z" />
                        </svg>
                    </div>

                    {/* Left Compartment: Cover Art */}
                    <div className="w-[88px] h-[88px] mx-[16px] shrink-0 bg-[#242428] rounded-[1px] shadow-[0_8px_16px_0_rgba(0,0,0,0.1),0_4px_32px_0_rgba(0,0,0,0.1)] outline outline-[1px] outline-[rgba(255,255,255,0.08)] outline-offset-[-1px] flex items-center justify-center overflow-hidden">
                        {item.album_art_url ? (
                            <img src={item.album_art_url} alt="Cover Art" className="w-full h-full object-cover" />
                        ) : (
                            <Music className="w-8 h-8 text-white/20" />
                        )}
                    </div>

                    {/* Right Compartment: Metadata */}
                    <div className="flex-1 min-w-0 pr-[70px] pt-[16px] pb-[16px] flex flex-col justify-center h-full text-[16px]">
                        <div className="flex flex-col min-w-0 w-full mb-auto mt-[4px]">
                            <h1 className="font-medium text-[16px] leading-[1.5] m-0 whitespace-nowrap overflow-hidden text-ellipsis" title={item.title}>
                                {item.title}
                            </h1>
                            <span className="font-semibold text-[12px] leading-[1.5] tracking-[0.18px] text-[rgba(255,255,255,0.6)] whitespace-nowrap overflow-hidden text-ellipsis mt-[2px]" title={item.artist}>
                                {item.artist}
                            </span>
                        </div>
                    </div>

                    {/* Action Button disguised as Play trigger */}
                    <a 
                        href={item.tidal_url || `https://listen.tidal.com/search?q=${encodeURIComponent(item.artist + ' ' + item.title)}`} 
                        target="_blank" 
                        rel="noreferrer"
                        className="absolute right-[16px] bottom-[16px] w-[80px] h-[36px] bg-white text-black font-semibold text-[12px] rounded-full flex items-center justify-center shadow-[0_4px_8px_0_rgba(0,0,0,0.1),0_2px_16px_0_rgba(0,0,0,0.1)] hover:bg-[#e6e6e6] transition-colors"
                    >
                        {item.tidal_url ? "Tidal" : "Search"}
                    </a>
                </div>
            )}

        {/* Action Buttons & Selectors */}
        <div className="flex flex-row shrink-0 items-center justify-between">
          <div className="flex flex-row items-center gap-3 w-full">
              <Button 
                variant="ghost" 
                size="icon"
                className="text-muted-foreground hover:text-foreground hover:bg-muted shrink-0 h-8 w-8"
                onClick={() => setShowSets(!showSets)}
                aria-label={showSets ? "Hide Details" : "Show Details"}
              >
                {showSets ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </Button>

              <div className="flex flex-wrap items-center gap-2 overflow-hidden max-h-[60px]">
                  {uniqueSelectors.length > 0 && (
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mr-1">Selectors</span>
                  )}
                  {uniqueSelectors.map((selector, i) => (
                      <a 
                          key={i} 
                          href={selector.url || `https://listen.tidal.com/search/artists?q=${encodeURIComponent(selector.name)}`}
                          target="_blank"
                          rel="noreferrer"
                          className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground bg-muted/30 hover:bg-muted/60 hover:text-foreground transition-colors px-2 py-1 rounded-md max-w-xs truncate"
                      >
                          {selector.image_url && <img src={selector.image_url} alt="" className="w-4 h-4 rounded-full object-cover grayscale-[0.5]" />}
                          <span className="truncate">{selector.name}</span>
                      </a>
                  ))}
              </div>
          </div>
        </div>
      </div>
      {/* Expandable Details */}
      {showSets && (
        <CardContent className="p-0 border-t border-border bg-muted/10 rounded-b-xl overflow-hidden">
          <div className="p-4 space-y-6">
            
            {/* Played By */}
            <div>
              <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground mb-3 block">Played By</span>
              <div className="w-full overflow-x-auto">
                  <table className="w-full text-sm text-left">
                      <thead className="border-b border-border/50 text-muted-foreground">
                          <tr>
                              <th className="pb-2 font-medium pl-2">Selector</th>
                              <th className="pb-2 font-medium">Venue</th>
                              <th className="pb-2 font-medium text-right pr-2">Date</th>
                          </tr>
                      </thead>
                      <tbody className="divide-y divide-border/20">
                          {item.parsed_tracklists?.map((tl, i) => {
                              let formattedDate = tl.date;
                              if (tl.date) {
                                  const parts = tl.date.split('-');
                                  if (parts.length === 3) formattedDate = `${parts[2]}/${parts[1]}/${parts[0]}`;
                              }
                              return (
                                  <tr key={i} className="hover:bg-muted/30">
                                      <td className="py-3 pr-4 pl-2">
                                          <div className="flex flex-wrap items-center gap-1.5">
                                              {tl.selectors?.map((s, idx) => (
                                                  <React.Fragment key={idx}>
                                                      <a href={s.url || `https://listen.tidal.com/search/artists?q=${encodeURIComponent(s.name)}`} target="_blank" rel="noreferrer" className="text-primary hover:text-primary/80 transition-colors font-medium flex items-center gap-1.5 underline underline-offset-2">
                                                          {s.image_url && <img src={s.image_url} alt="" className="w-6 h-6 rounded-full object-cover shadow-sm" />}
                                                          {s.name}
                                                      </a>
                                                      {idx < (tl.selectors?.length || 0) - 1 && (
                                                          <span className="text-muted-foreground text-xs">&amp;</span>
                                                      )}
                                                  </React.Fragment>
                                              ))}
                                          </div>
                                      </td>
                                      <td className="py-3 pr-4">
                                          {tl.venue ? (
                                              <a href={tl.url} target="_blank" rel="noreferrer" className="text-primary hover:text-primary/80 transition-colors underline underline-offset-2">
                                                  {tl.venue}
                                              </a>
                                          ) : (
                                              <a href={tl.url} target="_blank" rel="noreferrer" className="text-primary hover:text-primary/80 transition-colors underline underline-offset-2">
                                                  [Tracklist]
                                              </a>
                                          )}
                                      </td>
                                      <td className="py-3 whitespace-nowrap text-muted-foreground text-right tabular-nums text-xs pr-2">
                                          {formattedDate}
                                      </td>
                                  </tr>
                              );
                          })}
                      </tbody>
                  </table>
              </div>
            </div>

            {/* Artists */}
            <div>
              <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground mb-3 block">Artists</span>
              <div className="flex flex-wrap items-center gap-4">
                  {item.parsed_artists && item.parsed_artists.length > 0 ? (
                      item.parsed_artists.map((pa, i) => (
                          <a 
                              key={i} 
                              href={pa.url} 
                              target="_blank" 
                              rel="noreferrer" 
                              className="text-primary hover:text-primary/80 transition-colors font-medium flex items-center gap-2 text-sm underline underline-offset-2"
                          >
                              {pa.image_url && <img src={pa.image_url} alt="" className="w-6 h-6 rounded-full object-cover shadow-sm" />}
                              {pa.name}
                          </a>
                      ))
                  ) : (
                      <span className="text-muted-foreground font-medium text-sm">{item.artist}</span>
                  )}
              </div>
            </div>

            {/* Rationale */}
            {item.reason && (
                <div>
                    <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground mb-2 block">Rationale</span>
                    <p className="text-sm text-foreground leading-relaxed pl-1" title={item.reason}>
                        {item.reason}
                    </p>
                </div>
            )}
            
          </div>
        </CardContent>
      )}
    </Card>
  );
}

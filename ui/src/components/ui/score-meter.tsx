import React from "react";
import { cn } from "@/lib/utils";

interface ScoreMeterProps {
  score: number;
  baseScore?: number;
  daysSinceEval?: number;
  className?: string;
  segments?: number;
}

export function ScoreMeter({ score, baseScore, daysSinceEval, className, segments = 12 }: ScoreMeterProps) {
  if (score === null || score === undefined) {
    return (
      <div className={cn("flex items-center gap-3", className)} title="Unreviewed">
        <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
          Score
        </span>
        <div className="flex items-center gap-1">
          {Array.from({ length: segments }).map((_, i) => (
            <div key={i} className="h-4 w-4 rounded-[2px] transition-all bg-muted/30" />
          ))}
        </div>
        <span className="tabular-nums text-sm font-semibold text-muted-foreground">--</span>
      </div>
    );
  }

  const filled = Math.round((score / 100) * segments);

  let tooltip = `Score: ${score.toFixed(1)}`;
  if (baseScore !== undefined && baseScore !== score) {
    const diff = score - baseScore;
    tooltip = `Base score ${baseScore.toFixed(1)} · decayed ${diff.toFixed(1)} (evaluated ${daysSinceEval || 0}d ago)`;
  }

  return (
    <div className={cn("flex items-center gap-3", className)} title={tooltip}>
      <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
        Score
      </span>
      <div className="flex items-center gap-1">
        {Array.from({ length: segments }).map((_, i) => {
          const isFilled = i < filled;
          // Ramp opacity from 40% to 100% across the segments
          const opacity = 0.4 + (0.6 * (i / (segments - 1)));
          
          return (
            <div
              key={i}
              className={cn(
                "h-4 w-4 rounded-[2px] transition-all",
                isFilled ? "bg-primary" : "bg-muted/50"
              )}
              style={isFilled ? { opacity } : undefined}
            />
          );
        })}
      </div>
      <span className="tabular-nums text-sm font-semibold text-primary">
        {score.toFixed(0)}
      </span>
    </div>
  );
}

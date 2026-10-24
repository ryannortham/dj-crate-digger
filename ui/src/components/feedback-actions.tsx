import { ThumbsDown, SkipForward, ThumbsUp, X } from "lucide-react";
import type { Verdict } from "@/lib/types";
import { Button } from "@/components/ui/button";

export function FeedbackActions({
  name,
  verdict,
  disabled = false,
  pending = false,
  showLike = true,
  dismissLabel = "Skip",
  orientation = "horizontal",
  onReview,
}: {
  name: string;
  verdict?: Verdict | null;
  disabled?: boolean;
  pending?: boolean;
  showLike?: boolean;
  dismissLabel?: "Skip" | "Remove";
  orientation?: "horizontal" | "vertical";
  onReview: (verdict: Verdict) => void;
}) {
  return (
    <div
      className={`review-actions flex shrink-0 gap-1 ${orientation === "vertical" ? "flex-col" : ""}`}
    >
      {(
        [
          ["down", "Dislike", ThumbsDown],
          [
            "dismiss",
            dismissLabel,
            dismissLabel === "Remove" ? X : SkipForward,
          ],
          ["up", "Like", ThumbsUp],
        ] as const
      )
        .filter(([value]) => showLike || value !== "up")
        .sort((a, b) =>
          orientation === "vertical"
            ? ["up", "dismiss", "down"].indexOf(a[0]) -
              ["up", "dismiss", "down"].indexOf(b[0])
            : 0,
        )
        .map(([value, label, Icon]) => (
          <Button
            key={value}
            variant={verdict === value ? "secondary" : "ghost"}
            size="icon"
            className={`review-${value} size-9 data-[selected=true]:text-primary`}
            data-selected={verdict === value}
            aria-label={`${label} ${name}`}
            aria-pressed={verdict === value}
            tooltip={verdict === value ? `Undo ${label.toLowerCase()}` : label}
            disabled={disabled}
            aria-disabled={pending}
            onClick={(event) => {
              event.stopPropagation();
              onReview(value);
            }}
          >
            <Icon className="size-4" />
          </Button>
        ))}
    </div>
  );
}

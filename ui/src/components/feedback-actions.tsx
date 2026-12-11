import { ThumbsDown, SkipForward, ThumbsUp } from "lucide-react";
import type { Verdict } from "@/lib/types";
import { Button } from "@/components/ui/button";

const choices = [
  ["down", "Dislike", ThumbsDown],
  ["dismiss", "Skip", SkipForward],
  ["up", "Like", ThumbsUp],
] as const;

export function ReviewIcon({
  verdict,
  className = "size-4",
}: {
  verdict: string;
  className?: string;
}) {
  const Icon = choices.find(([value]) => value === verdict)?.[2];
  return Icon ? <Icon className={className} aria-hidden="true" /> : null;
}

export function FeedbackActions({
  name,
  verdict,
  disabled = false,
  pending = false,
  labelled = false,
  orientation = "horizontal",
  onReview,
}: {
  name: string;
  verdict?: Verdict | null;
  disabled?: boolean;
  pending?: boolean;
  labelled?: boolean;
  orientation?: "horizontal" | "vertical";
  onReview: (verdict: Verdict) => void;
}) {
  return (
    <div
      className={`review-actions flex shrink-0 gap-1 ${orientation === "vertical" ? "flex-col" : ""}`}
    >
      {choices
        .slice()
        .sort((a, b) =>
          orientation === "vertical"
            ? ["up", "dismiss", "down"].indexOf(a[0]) -
              ["up", "dismiss", "down"].indexOf(b[0])
            : 0,
        )
        .map(([value, label, Icon]) => (
          <Button
            key={value}
            variant={verdict === value ? "outline" : "ghost"}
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
            {labelled && <span>{label}</span>}
          </Button>
        ))}
    </div>
  );
}

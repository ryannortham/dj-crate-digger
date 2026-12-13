import { useMobile } from "@/hooks/use-mobile";
import { ThumbsDown, CircleMinus, SkipForward, ThumbsUp } from "lucide-react";
import type { Verdict } from "@/lib/types";
import { Button } from "@/components/ui/button";

const choices = [
  ["down", "Dislike", ThumbsDown],
  ["dismiss", "Pass", CircleMinus],
  ["up", "Like", ThumbsUp],
] as const;

export function ReviewIcon({
  verdict,
  className = "size-4",
}: {
  verdict: string;
  className?: string;
}) {
  const mobile = useMobile();
  const Icon =
    !mobile && verdict === "dismiss"
      ? SkipForward
      : choices.find(([value]) => value === verdict)?.[2];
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
  const mobile = useMobile();
  return (
    <div
      data-labelled={labelled || undefined}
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
        .map(([value, title, Symbol]) => {
          const label = !mobile && value === "dismiss" ? "Skip" : title;
          const Icon = !mobile && value === "dismiss" ? SkipForward : Symbol;
          return (
            <Button
              key={value}
              variant={verdict === value ? "outline" : "ghost"}
              size="icon"
              className={`review-${value} size-9 data-[selected=true]:text-primary`}
              data-selected={verdict === value}
              aria-label={`${label} ${name}`}
              aria-pressed={verdict === value}
              tooltip={
                mobile && verdict === value
                  ? `Undo ${label.toLowerCase()}`
                  : label
              }
              disabled={disabled}
              aria-disabled={pending}
              onClick={(event) => {
                event.stopPropagation();
                onReview(value);
              }}
            >
              <Icon className="size-4" />
              {labelled && (
                <span>
                  {verdict === value ? "Undo " : ""}
                  {label}
                </span>
              )}
            </Button>
          );
        })}
    </div>
  );
}

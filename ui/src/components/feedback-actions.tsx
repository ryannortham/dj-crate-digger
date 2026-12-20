import { useMobile } from "@/hooks/use-mobile";
import { Hand, ThumbsDown, ThumbsUp, type LucideProps } from "lucide-react";
import type { Verdict } from "@/lib/types";
import { Button } from "@/components/ui/button";

function PassIcon({ className, ...props }: LucideProps) {
  return <Hand className={`rotate-[24deg] ${className ?? ""}`} {...props} />;
}

const choices = [
  ["down", "Dislike", ThumbsDown, "D"],
  ["dismiss", "Pass", PassIcon, "S"],
  ["up", "Like", ThumbsUp, "L"],
] as const;
const verticalChoices = [...choices].reverse();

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
  target,
  verdict,
  disabled = false,
  pending = false,
  labelled = false,
  orientation = "horizontal",
  onReview,
}: {
  name: string;
  target?: "Selected" | "Now playing";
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
      role={target ? "group" : undefined}
      aria-label={target && `${target} · ${name}`}
      data-labelled={labelled || undefined}
      className={`review-actions flex shrink-0 gap-1 ${orientation === "vertical" ? "flex-col" : ""}`}
    >
      {target && <span className="review-target">{target}</span>}
      {(orientation === "vertical" ? verticalChoices : choices).map(
        ([value, label, Icon, key]) => {
          const shortcut = target === "Selected" ? key : undefined;
          return (
            <Button
              key={value}
              variant={verdict === value ? "outline" : "ghost"}
              size="icon"
              className={`review-${value} size-9 data-[selected=true]:text-primary`}
              data-selected={verdict === value}
              aria-label={`${label} ${name}`}
              aria-pressed={verdict === value}
              aria-keyshortcuts={shortcut}
              tooltip={
                mobile && verdict === value
                  ? `Undo ${label.toLowerCase()}`
                  : shortcut
                    ? `${label} (${shortcut})`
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
              {labelled && <span>{label}</span>}
            </Button>
          );
        },
      )}
    </div>
  );
}

import React from "react";
import { cn } from "@/lib/utils";

interface StatPillProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: "save" | "down" | "muted";
  label: string;
  value: React.ReactNode;
}

export function StatPill({ variant = "muted", label, value, className, ...props }: StatPillProps) {
  return (
    <span 
      className={cn(
        "px-2.5 py-0.5 rounded-full border text-sm font-medium whitespace-nowrap",
        variant === "save" && "bg-decision-save/10 text-decision-save border-decision-save/20",
        variant === "down" && "bg-decision-down/10 text-decision-down border-decision-down/20",
        variant === "muted" && "bg-muted/50 text-muted-foreground border-border/50",
        className
      )} 
      {...props}
    >
      {label}: {value}
    </span>
  );
}

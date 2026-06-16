import React from "react";
import { cn } from "@/lib/utils";

interface SectionLabelProps extends React.HTMLAttributes<HTMLSpanElement> {}

export function SectionLabel({ className, children, ...props }: SectionLabelProps) {
  return (
    <span 
      className={cn("text-sm font-medium text-foreground/80", className)} 
      {...props}
    >
      {children}
    </span>
  );
}

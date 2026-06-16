import React from "react";
import { cn } from "@/lib/utils";

interface ChipLinkProps extends React.AnchorHTMLAttributes<HTMLAnchorElement> {
  avatar?: string | null;
  variant?: "default" | "venue";
}

export function ChipLink({ avatar, variant = "default", className, children, ...props }: ChipLinkProps) {
  return (
    <a 
      className={cn(
        "flex items-center gap-1.5 text-sm font-medium px-2.5 py-1 rounded-md",
        "bg-muted/40 text-muted-foreground border border-transparent transition-colors",
        "hover:bg-primary/15 hover:text-primary hover:border-primary/30 max-w-xs truncate",
        className
      )}
      target="_blank"
      rel="noreferrer"
      {...props}
    >
      {variant === "default" && avatar && (
        <img src={avatar} alt="" className="w-5 h-5 rounded-full object-cover shrink-0 grayscale-[0.5] group-hover:grayscale-0 transition-all" />
      )}
      <span className="truncate">{children}</span>
    </a>
  );
}

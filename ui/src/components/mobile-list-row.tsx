import type { ComponentProps, ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import "./mobile-list-row.css";

type RowVariant = "icon" | "portrait" | "cover";

/** One navigation target. Keep independent actions, such as playback, outside it. */
export function MobileListRow({
  variant,
  leading,
  trailing,
  children,
  className,
  ...props
}: Omit<ComponentProps<"button">, "type"> & {
  variant: RowVariant;
  leading: ReactNode;
  trailing?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Button
      {...props}
      type="button"
      variant="ghost"
      className={cn("mobile-list-row", className)}
      data-leading={variant}
    >
      {leading}
      <span className="mobile-row-copy">{children}</span>
      {trailing}
      <ChevronRight className="mobile-row-chevron size-4" aria-hidden="true" />
    </Button>
  );
}

export function MobileListRowSkeleton({
  variant,
  trailing,
}: {
  variant: RowVariant;
  trailing?: ReactNode;
}) {
  return (
    <div className="mobile-list-row" data-leading={variant} aria-hidden="true">
      <Skeleton
        className={variant === "portrait" ? "rounded-full" : undefined}
      />
      <div className="mobile-row-copy space-y-2">
        <Skeleton className="h-4 w-24 max-w-full" />
        {variant !== "icon" && <Skeleton className="h-3 w-32 max-w-full" />}
      </div>
      {trailing}
      <Skeleton className="mobile-row-chevron size-4" />
    </div>
  );
}

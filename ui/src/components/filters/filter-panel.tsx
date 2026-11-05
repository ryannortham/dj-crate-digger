import type { ComponentProps } from "react";
import { CollapsibleContent } from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";

/** Place inside a controlled Collapsible; --filter-panel-gap sets optional spacing. */
export function FilterPanel({
  children,
  className,
  ...props
}: Omit<ComponentProps<typeof CollapsibleContent>, "asChild">) {
  return (
    <CollapsibleContent className={cn("filter-panel", className)} {...props}>
      <div className="filter-panel-content">{children}</div>
    </CollapsibleContent>
  );
}

import type { ReactNode, Ref } from "react";
import { Info } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";

export function InspectorSection({
  title,
  value = title,
  panel,
  rows,
  triggerRef,
  count,
  subtitle,
  help,
  className = "",
  children,
}: {
  title: string;
  value?: string;
  panel?: boolean;
  rows?: boolean;
  triggerRef?: Ref<HTMLButtonElement>;
  count?: number;
  subtitle?: ReactNode;
  help?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <AccordionItem
      value={value}
      className={`border-0 ${className}`}
      data-mobile-panel={panel ? "list" : undefined}
    >
      <div className="-mx-2 grid grid-cols-[auto_1fr] items-center [&>h3]:col-span-2 [&>h3]:col-start-1 [&>h3]:row-start-1 [&>h3]:grid [&>h3]:grid-cols-subgrid">
        <AccordionTrigger
          ref={triggerRef}
          data-mobile-trigger={panel || undefined}
          className="inspector-trigger col-span-2 grid grid-cols-subgrid items-center gap-0 px-2 py-3 [&>svg]:justify-self-end [&>svg]:translate-y-0"
        >
          <span>
            {title}
            {count !== undefined && ` · ${count}`}
            {subtitle && (
              <span className="mobile-row-subtitle">{subtitle}</span>
            )}
          </span>
        </AccordionTrigger>
        {help && (
          <Button
            variant="ghost"
            size="icon-xs"
            className="z-10 col-start-2 row-start-1 ml-2 justify-self-start text-muted-foreground"
            aria-label={`About ${title.toLowerCase()}`}
            tooltip={help}
          >
            <Info className="size-4" />
          </Button>
        )}
      </div>
      <AccordionContent>
        <div className="space-y-3" data-mobile-rows={rows || undefined}>
          {children}
        </div>
      </AccordionContent>
    </AccordionItem>
  );
}

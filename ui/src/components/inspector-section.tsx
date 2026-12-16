import type { ReactNode, Ref } from "react";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { Info } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";

export function InspectorSection({
  ref,
  title,
  value = title,
  panel = true,
  rows,
  triggerRef,
  count,
  subtitle,
  help,
  className = "",
  children,
}: {
  ref?: Ref<HTMLDivElement>;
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
      ref={ref}
      value={value}
      className={`inspector-section border-0 ${className}`}
      data-mobile-panel={panel ? "list" : undefined}
    >
      <div className="inspector-section-heading -mx-2 grid items-center [&>h3]:col-span-2 [&>h3]:col-start-1 [&>h3]:row-start-1 [&>h3]:grid [&>h3]:grid-cols-subgrid">
        <AccordionTrigger
          ref={triggerRef}
          data-mobile-trigger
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
          <Popover>
            <PopoverTrigger asChild>
              <Button
                variant="ghost"
                size="icon-xs"
                className="z-10 size-11 col-start-2 row-start-1 justify-self-start text-muted-foreground"
                aria-label={`About ${title.toLowerCase()}`}
                tooltip={false}
              >
                <Info className="size-4" />
              </Button>
            </PopoverTrigger>
            <PopoverContent
              aria-label={`About ${title.toLowerCase()}`}
              collisionPadding={16}
              className="z-[70] max-w-[calc(100vw-2rem)] p-3 text-sm"
            >
              {help}
            </PopoverContent>
          </Popover>
        )}
      </div>
      <AccordionContent>
        <div
          className="inspector-content space-y-3"
          data-mobile-rows={rows || undefined}
        >
          {children}
        </div>
      </AccordionContent>
    </AccordionItem>
  );
}

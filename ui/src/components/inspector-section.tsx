import type { ReactNode } from "react";
import { Info } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";

export function InspectorSection({
  title,
  count,
  help,
  className = "",
  children,
}: {
  title: string;
  count?: number;
  help?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <AccordionItem value={title} className={`border-0 ${className}`}>
      <div className="-mx-2 grid grid-cols-[auto_1fr] items-center [&>h3]:col-span-2 [&>h3]:col-start-1 [&>h3]:row-start-1 [&>h3]:grid [&>h3]:grid-cols-subgrid">
        <AccordionTrigger className="col-span-2 grid grid-cols-subgrid items-center gap-0 px-2 py-3 [&>svg]:justify-self-end [&>svg]:translate-y-0">
          <span>
            {title}
            {count !== undefined && ` · ${count}`}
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
        <div className="space-y-3">{children}</div>
      </AccordionContent>
    </AccordionItem>
  );
}

import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./ui/button";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "./ui/collapsible";

export function ErrorDetails({
  children,
  compact = false,
}: {
  children: ReactNode;
  compact?: boolean;
}) {
  return (
    <Collapsible
      className={compact ? "min-w-0" : "error-details"}
      data-slot="error-details"
    >
      <CollapsibleTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          className="group -ml-2 justify-start text-muted-foreground"
        >
          <ChevronDown
            className="transition-transform duration-(--motion-content) group-data-[state=open]:rotate-180 motion-reduce:transition-none"
            aria-hidden="true"
          />
          Technical details
        </Button>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <pre className="error-details-log select-text">{children}</pre>
      </CollapsibleContent>
    </Collapsible>
  );
}

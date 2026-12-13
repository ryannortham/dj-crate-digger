import { MobilePanel } from "@/components/screen";
import { useMobile } from "@/hooks/use-mobile";
import { MobileRowContent } from "@/components/mobile-list-row";
import { type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import {
  Collapsible,
  CollapsibleTrigger,
  CollapsibleContent,
} from "@/components/ui/collapsible";
import { Failure, Loading } from "@/components/shared";
import { Skeleton } from "@/components/ui/skeleton";

export function GroupingSection({
  id,
  title,
  help,
  loading,
  error,
  retry,
  children,
}: {
  id: string;
  title: string;
  help: string;
  loading?: string;
  error?: Error | null;
  retry?: () => void;
  children: ReactNode;
}) {
  const compact = useMobile();
  const helpId = `${id}-help`;
  return (
    <MobilePanel variant="list">
      <Collapsible asChild>
        <section className="name-section" aria-labelledby={id}>
          <header>
            <h2 id={id}>
              <CollapsibleTrigger
                className="grouping-section-trigger"
                data-mobile-trigger
                aria-label={compact ? title : undefined}
                aria-describedby={helpId}
              >
                {compact ? (
                  <>
                    <MobileRowContent
                      subtitle={
                        <span id={helpId} className="grouping-section-help">
                          {help}
                        </span>
                      }
                    >
                      {title}
                    </MobileRowContent>
                    <ChevronDown aria-hidden="true" />
                  </>
                ) : (
                  <>
                    <ChevronRight size={18} aria-hidden="true" />
                    {title}
                  </>
                )}
              </CollapsibleTrigger>
            </h2>
            {!compact && (
              <p id={helpId} className="grouping-section-help">
                {help}
              </p>
            )}
          </header>
          <CollapsibleContent className="grouping-section-content">
            {loading ? (
              <Loading text={loading}>
                <div className="space-y-3">
                  {[0, 1, 2].map((row) => (
                    <Skeleton key={row} className="h-10 w-full" />
                  ))}
                </div>
              </Loading>
            ) : error ? (
              <Failure error={error} retry={retry} />
            ) : (
              children
            )}
          </CollapsibleContent>
        </section>
      </Collapsible>
    </MobilePanel>
  );
}

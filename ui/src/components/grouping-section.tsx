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
import { Failure, ListLoading } from "@/components/shared";
import { LoadingTransition } from "@/components/loading-transition";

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
            <LoadingTransition
              loading={!!loading}
              fallback={<ListLoading label={loading ?? "Loading…"} />}
            >
              {error ? <Failure error={error} retry={retry} /> : children}
            </LoadingTransition>
          </CollapsibleContent>
        </section>
      </Collapsible>
    </MobilePanel>
  );
}

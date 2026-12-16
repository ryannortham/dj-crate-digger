import { MobilePanel } from "@/components/screen";
import { SettingsTrigger } from "@/components/settings-disclosure";
import { type ReactNode } from "react";
import { Collapsible, CollapsibleContent } from "@/components/ui/collapsible";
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
  const helpId = `${id}-help`;
  return (
    <MobilePanel variant="list">
      <Collapsible asChild>
        <section className="name-section" aria-labelledby={id}>
          <header>
            <h2 id={id} aria-label={title}>
              <SettingsTrigger
                variant="collapsible"
                aria-label={title}
                aria-describedby={helpId}
                subtitle={
                  <span id={helpId} className="grouping-section-help">
                    {help}
                  </span>
                }
              >
                {title}
              </SettingsTrigger>
            </h2>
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

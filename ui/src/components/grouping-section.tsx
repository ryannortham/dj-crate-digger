import { MobilePanel, SearchField } from "@/components/screen";
import { InputGroupInput } from "@/components/ui/input-group";
import { useMobile } from "@/hooks/use-mobile";
import { SettingsTrigger } from "@/components/settings-disclosure";
import { useState, type ReactNode } from "react";
import { Collapsible, CollapsibleContent } from "@/components/ui/collapsible";
import { Failure, ListLoading } from "@/components/shared";
import { LoadingTransition } from "@/components/loading-transition";

/** Keep matching groups intact so users can compare all aliases and retain edits. */
export function useGroupSearch<T>(
  label: string,
  groups: T[],
  names: (group: T) => string[],
) {
  const mobile = useMobile();
  const [search, setSearch] = useState("");
  const term = mobile ? "" : search.trim().toLocaleLowerCase();
  const matches = term
    ? new Set(
        groups.filter((group) =>
          names(group).some((name) => name.toLocaleLowerCase().includes(term)),
        ),
      )
    : undefined;
  return {
    hidden: (group: T) => !!matches && !matches.has(group),
    clear: () => setSearch(""),
    field: !mobile && (groups.length > 0 || search) && (
      <>
        <SearchField className="max-w-sm">
          <InputGroupInput
            type="search"
            aria-label={label}
            placeholder={`${label}…`}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </SearchField>
        {matches?.size === 0 && <p role="status">No matching groups.</p>}
      </>
    ),
  };
}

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

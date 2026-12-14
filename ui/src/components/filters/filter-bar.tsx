import type { ReactNode } from "react";
import { X } from "lucide-react";
import type { FilterValue } from "@/lib/filters";
import { GenreTag } from "@/components/genre-tag";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function FilterBar<Kind extends string>({
  label,
  heading = "Filters:",
  filters,
  onChange,
  renderIcon,
  children,
  disabled = false,
}: {
  label: string;
  heading?: ReactNode;
  filters: FilterValue<Kind>[];
  onChange: (filters: FilterValue<Kind>[]) => void;
  renderIcon?: (filter: FilterValue<Kind>) => ReactNode;
  children?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <fieldset
      disabled={disabled}
      className="flex min-w-0 items-start gap-2"
      aria-label={label}
    >
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
        {heading && (
          <h2 className="shrink-0 text-sm font-medium text-muted-foreground">
            {heading}
          </h2>
        )}
        {children}
        {filters.map((filter, index) => {
          const key = `${filter.kind}:${filter.value}`;
          const button = (
            <button
              type="button"
              data-kind={filter.kind}
              data-search={
                (filter.kind === "contains" &&
                  filters.findIndex((item) => item.kind === "contains") ===
                    index) ||
                undefined
              }
              className="min-w-0 max-w-full text-left hover:bg-secondary-hover"
              aria-label={`Remove ${filter.label} filter`}
              onClick={() => onChange(filters.filter((_, i) => i !== index))}
            >
              {renderIcon?.(filter)}
              <span data-slot="badge-label" className="min-w-0 truncate">
                {filter.label}
              </span>
              <X className="shrink-0" />
            </button>
          );
          return filter.kind === "genres" && filter.value !== "0" ? (
            <GenreTag key={key} asChild>
              {button}
            </GenreTag>
          ) : (
            <Badge key={key} variant="secondary" asChild>
              {button}
            </Badge>
          );
        })}
      </div>
      {!!filters.length && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => onChange([])}
        >
          Reset
          <X />
        </Button>
      )}
    </fieldset>
  );
}

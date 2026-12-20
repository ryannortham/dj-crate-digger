import type { FilterOption } from "@/lib/filters";
import { GenreTag } from "@/components/genre-tag";
import { Badge } from "@/components/ui/badge";

export function FilterOptionContent({ option }: { option: FilterOption }) {
  return (
    <>
      {option.icon}
      {option.presentation === "genre" ? (
        <GenreTag className="shrink">{option.filter.label}</GenreTag>
      ) : option.presentation ? (
        <Badge
          variant={option.presentation === "badge" ? "secondary" : "plain"}
          className="max-w-full truncate"
        >
          {option.filter.label}
        </Badge>
      ) : option.description ? (
        <span className="min-w-0">
          {option.filter.label}
          <span className="block text-xs text-muted-foreground whitespace-normal">
            {option.description}
          </span>
        </span>
      ) : (
        <span className="min-w-0 truncate">{option.filter.label}</span>
      )}
    </>
  );
}

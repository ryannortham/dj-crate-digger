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
      ) : (
        <span className="min-w-0 truncate">{option.filter.label}</span>
      )}
    </>
  );
}

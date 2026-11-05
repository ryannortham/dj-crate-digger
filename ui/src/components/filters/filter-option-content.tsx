import type { FilterOption } from "@/lib/filters";
import { Badge } from "@/components/ui/badge";

export function FilterOptionContent({ option }: { option: FilterOption }) {
  return (
    <>
      {option.icon}
      {option.badge ? (
        <Badge variant="secondary" className="max-w-full truncate">
          {option.filter.label}
        </Badge>
      ) : (
        <span
          className={
            option.filter.kind === "genres" && option.filter.value === "0"
              ? "min-w-0 truncate border border-transparent px-2 py-0.5 text-xs font-medium"
              : "min-w-0 truncate"
          }
        >
          {option.filter.label}
        </span>
      )}
    </>
  );
}

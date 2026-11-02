import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { loadGenres } from "@/lib/genres";
import { Skeleton } from "@/components/ui/skeleton";
import { Hint } from "@/components/ui/tooltip";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

export function GenreFilter({
  value,
  onChange,
}: {
  value: number | null;
  onChange: (value: number | null) => void;
}) {
  const query = useQuery({
    queryKey: ["genres"],
    queryFn: ({ signal }) => loadGenres(signal),
  });
  const buckets =
    query.data?.buckets?.filter((bucket) => bucket.state === "active") ?? [];
  useEffect(() => {
    if (
      query.data?.buckets &&
      value &&
      !query.data.buckets.some((b) => b.id === value && b.state === "active")
    ) {
      onChange(null);
    }
  }, [query.data, value, onChange]);
  if (query.isPending)
    return <Skeleton className="h-9 w-36 shrink-0 rounded-md" />;
  return (
    <Select
      value={value == null ? "all" : String(value)}
      onValueChange={(v) => onChange(v === "all" ? null : Number(v))}
    >
      <Hint content={query.isError ? "Could not load genres" : undefined}>
        <span className="inline-flex">
          <SelectTrigger
            aria-label="Filter by genre"
            className="w-36 shrink-0"
            disabled={query.isError}
          >
            <SelectValue placeholder="All genres" />
          </SelectTrigger>
        </span>
      </Hint>
      <SelectContent position="popper">
        <SelectItem value="all">All genres</SelectItem>
        <SelectItem value="0">No genre yet</SelectItem>
        {buckets.map((bucket) => (
          <SelectItem key={bucket.id} value={String(bucket.id)}>
            {bucket.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

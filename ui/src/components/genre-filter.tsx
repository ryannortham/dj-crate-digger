import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Skeleton } from "@/components/ui/skeleton";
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
    queryFn: () =>
      api<{ buckets: { id: number; name: string; state: string }[] }>(
        "/api/genres",
      ),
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
      <SelectTrigger
        aria-label="Filter by genre"
        className="w-36 shrink-0"
        disabled={query.isError}
        title={query.isError ? "Could not load genres" : undefined}
      >
        <SelectValue placeholder="All genres" />
      </SelectTrigger>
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

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Track } from "@/lib/types";

export function useTrackDetail(id?: number, watchGenre = false) {
  return useQuery({
    queryKey: ["track", id ?? null],
    queryFn: () => api<Track>(`/api/tracks/${id}`),
    enabled: id != null,
    refetchInterval: (query) =>
      watchGenre && !query.state.data?.primary_genre ? 5000 : false,
  });
}

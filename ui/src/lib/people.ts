import { api, queryClient } from "@/lib/api";
import type { PersonProfile, Role } from "@/lib/types";

export const profilePageSize = 20;

export function getProfile(id: number, role?: Role, offset = 0) {
  return api<PersonProfile>(
    `/api/people/${id}?${new URLSearchParams({ ...(role ? { role } : {}), limit: String(profilePageSize), offset: String(offset), include_recommendations: "false" })}`,
  );
}

export function prefetchProfile(id?: number) {
  if (id)
    void queryClient.prefetchQuery({
      queryKey: ["people", id],
      queryFn: () => getProfile(id),
    });
}

import { api, queryClient } from "@/lib/api";
import type { PersonProfile, Role } from "@/lib/types";

export const profilePageSize = 20;

export async function getProfile(id: number, role?: Role, offset = 0) {
  const profile = await api<PersonProfile>(
    `/api/people/${id}?${new URLSearchParams({ ...(role ? { role } : {}), limit: String(profilePageSize), offset: String(offset), include_recommendations: "false" })}`,
  );
  // Tracks is scoped to the resolved role. Collection can still have songs
  // by this artist even when there is nothing to rank for that role.
  if (profile.tracks === 0 && profile.recommendations === null) {
    profile.recommendations = {
      items: [],
      total: 0,
      limit: profilePageSize,
      offset,
    };
  }
  return profile;
}

export function prefetchProfile(id?: number) {
  if (id)
    void queryClient.prefetchQuery({
      queryKey: ["people", id],
      queryFn: () => getProfile(id),
    });
}

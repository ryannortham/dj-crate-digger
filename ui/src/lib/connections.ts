import { api, json, queryClient } from "@/lib/api";
import type { ConnectionField, Integration, SettingValue } from "@/lib/types";

const keyOf = (item: Integration) => `${item.kind}/${item.name}`;

export async function saveConnectionField(
  integration: Integration,
  field: ConnectionField,
  value: SettingValue,
) {
  if (field.type === "password" && !String(value).trim()) return "";
  let saved: Integration;
  try {
    saved = await api<Integration>(
      `/api/integrations/${keyOf(integration)}`,
      json("PATCH", { field: field.key, value }),
    );
  } catch (error) {
    if (field.type === "password") throw error;
    const rows = await api<Integration[]>("/api/integrations").catch(() => []);
    const row = rows.find((item) => keyOf(item) === keyOf(integration));
    if (row?.fields?.find((item) => item.key === field.key)?.value !== value)
      throw error;
    saved = row;
  }
  queryClient.setQueryData<Integration[]>(["integrations"], (rows) =>
    rows?.map((row) => (keyOf(row) === keyOf(saved) ? saved : row)),
  );
  if (field.key === "enabled" && integration.kind === "provider") {
    for (const key of ["library", "track", "people", "artwork-people"])
      void queryClient.invalidateQueries({ queryKey: [key] });
  }
  return saved.fields?.find((item) => item.key === field.key)?.value ?? value;
}

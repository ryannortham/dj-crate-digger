import { api, json, queryClient } from "@/lib/api";
import type {
  ConnectionField,
  Integration,
  Settings,
  SettingValue,
} from "@/lib/types";

const keyOf = (item: Integration) => `${item.kind}/${item.name}`;

async function saveJudgeEnabled(value: SettingValue) {
  let settings: Settings;
  try {
    settings = await api<Settings>(
      "/api/settings",
      json("PATCH", { judge_enabled: value }),
    );
  } catch (error) {
    const actual = await api<Settings>("/api/settings").catch(() => null);
    if (actual?.judge_enabled !== value) throw error;
    settings = actual;
  }
  queryClient.setQueryData(["settings"], settings);
  void queryClient.invalidateQueries({ queryKey: ["status"] });
  void queryClient.invalidateQueries({ queryKey: ["integrations"] });
  return settings.judge_enabled;
}

export async function saveConnectionField(
  integration: Integration,
  field: ConnectionField,
  value: SettingValue,
) {
  if (field.type === "password" && !String(value).trim()) return "";
  if (integration.kind === "judge" && field.key === "enabled") {
    return saveJudgeEnabled(value);
  }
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
  updateDownloadsEnabled(field, value);
  void queryClient.invalidateQueries({ queryKey: ["status"] });
  if (integration.kind === "judge") {
    void queryClient.invalidateQueries({ queryKey: ["integrations"] });
    saved = {
      ...saved,
      enabled: integration.enabled,
      fields: [
        ...(integration.fields || []).filter((item) => item.key === "enabled"),
        ...(saved.fields || []),
      ],
    };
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

function updateDownloadsEnabled(field: ConnectionField, value: SettingValue) {
  if (field.key === "acquisition.enabled")
    queryClient.setQueryData(["downloads-enabled"], value);
}

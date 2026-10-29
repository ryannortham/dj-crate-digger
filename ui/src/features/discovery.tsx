import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@tanstack/react-query";
import { api, json } from "@/lib/api";
import { flushDrafts } from "@/lib/autosave";
import type { Settings, SettingValue } from "@/lib/types";
import { settingFields, type SettingSpec } from "@/lib/settings";
import { useAutosave } from "@/hooks/use-autosave";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Field, FieldLabel, FieldTitle } from "@/components/ui/field";
import { Failure, Loading, SaveFeedback } from "@/components/shared";
async function save(key: string, value: SettingValue) {
  try {
    return (
      await api<Settings>("/api/settings", json("PATCH", { [key]: value }))
    )[key];
  } catch (error) {
    const actual = await api<Settings>("/api/settings").catch(() => null);
    if (actual?.[key] === value) return value;
    throw error;
  }
}
function PreferenceSetting({
  spec,
  settings,
}: {
  spec: SettingSpec;
  settings: Settings;
}) {
  const draft = useAutosave(
    `setting/${spec.key}`,
    settings[spec.key] ?? spec.default,
    (value) => save(spec.key, value),
  );
  const choices =
    spec.zeroIsOff && Number(draft.value) > 0
      ? spec.options.filter(([amount]) => amount > 0)
      : spec.options;
  const nearest = choices.reduce((best, option) =>
    Math.abs(option[0] - Number(draft.value)) <
    Math.abs(best[0] - Number(draft.value))
      ? option
      : best,
  );
  return (
    <div
      className="discovery-group"
      data-setting={spec.key}
      aria-busy={draft.saving}
    >
      <h3 id={`label-${spec.key}`}>{spec.label}</h3>
      <RadioGroup
        orientation="horizontal"
        aria-labelledby={`label-${spec.key}`}
        aria-describedby={`effect-${spec.key}`}
        value={String(nearest[0])}
        onValueChange={(value) => {
          draft.edit(Number(value));
          void draft.flush();
        }}
        className="setting-choices mt-4 grid grid-cols-5 gap-2"
      >
        {spec.options.map(([value, label]) => (
          <FieldLabel
            key={value}
            htmlFor={`${spec.key}-${value}`}
            className="setting-choice min-w-0 cursor-pointer [&>[data-slot=field]]:p-2"
          >
            <Field className="min-h-16 items-center justify-center gap-2 [&>*]:w-auto">
              <RadioGroupItem
                id={`${spec.key}-${value}`}
                value={String(value)}
                aria-label={label}
                onClick={() => {
                  if (Number(draft.value) !== value) {
                    draft.edit(value);
                    void draft.flush();
                  }
                }}
              />
              <FieldTitle className="text-center text-[0.75rem] sm:text-sm">
                {label}
              </FieldTitle>
            </Field>
          </FieldLabel>
        ))}
      </RadioGroup>
      <div
        id={`effect-${spec.key}`}
        className="setting-effects mt-3 text-sm text-muted-foreground"
        aria-live="polite"
        aria-atomic="true"
      >
        {spec.options.map(([value, , description]) => (
          <span
            key={value}
            className={value === nearest[0] ? "setting-effect" : undefined}
            aria-hidden={value !== nearest[0]}
          >
            {description}
          </span>
        ))}
      </div>
      {draft.error && (
        <SaveFeedback
          {...draft}
          saving={false}
          retry={() => void draft.flush()}
        />
      )}
    </div>
  );
}
export function Discovery() {
  const settings = useQuery({
    queryKey: ["settings"],
    queryFn: async () => {
      await flushDrafts("setting/");
      return api<Settings>("/api/settings");
    },
    staleTime: 0,
  });
  if (settings.isPending)
    return (
      <Loading text="Loading settings…">
        <section className="discovery-settings">
          {settingFields.map((spec) => (
            <div className="discovery-group" key={spec.key}>
              <h3>{spec.label}</h3>
              <div className="setting-choices mt-4 grid grid-cols-5 gap-2">
                {spec.options.map(([value]) => (
                  <Skeleton key={value} className="h-16 w-full" />
                ))}
              </div>
              <div className="setting-effects mt-3 text-sm">
                <Skeleton className="h-[1lh] w-4/5" />
              </div>
            </div>
          ))}
        </section>
      </Loading>
    );
  if (settings.error)
    return (
      <Failure error={settings.error} retry={() => void settings.refetch()} />
    );
  return (
    <section className="discovery-settings" aria-label="Discovery preferences">
      {settingFields.map((spec) => (
        <PreferenceSetting
          key={spec.key}
          spec={spec}
          settings={settings.data}
        />
      ))}
    </section>
  );
}

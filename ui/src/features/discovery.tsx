import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@tanstack/react-query";
import { api, json } from "@/lib/api";
import { flushDrafts } from "@/lib/autosave";
import type { Settings, SettingValue, Status } from "@/lib/types";
import { settingFields, type SettingSpec } from "@/lib/settings";
import { useAutosave } from "@/hooks/use-autosave";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Field, FieldLabel, FieldTitle } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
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
function TasteField({
  name,
  label,
  placeholder,
  value,
}: {
  name: string;
  label: string;
  placeholder: string;
  value: SettingValue;
}) {
  const draft = useAutosave(`setting/${name}`, value, (value) =>
    save(name, value),
  );
  return (
    <Field className="preference-field gap-2" aria-busy={draft.saving}>
      <FieldLabel htmlFor={`taste-${name}`}>{label}</FieldLabel>
      <Textarea
        id={`taste-${name}`}
        value={String(draft.value)}
        placeholder={placeholder}
        onChange={(event) => draft.edit(event.target.value)}
        onBlur={() => void draft.flush()}
        className="min-h-28"
      />
      <SaveFeedback {...draft} retry={() => void draft.flush()} />
    </Field>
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
  const status = useQuery({
    queryKey: ["status"],
    queryFn: () => api<Status>("/api/status"),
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
        <section className="discovery-group grid gap-3">
          <h3>Taste</h3>
          <div className="mt-5 grid gap-5 sm:grid-cols-2">
            {["More of", "Less of"].map((label) => (
              <div className="preference-field grid gap-2" key={label}>
                <span className="text-sm font-medium">{label}</span>
                <Skeleton className="min-h-28 w-full" />
                <div className="save-status" />
              </div>
            ))}
          </div>
          <Skeleton className="h-5 w-4/5" />
        </section>
      </Loading>
    );
  if (settings.error)
    return (
      <Failure error={settings.error} retry={() => void settings.refetch()} />
    );
  return (
    <>
      <section
        className="discovery-settings"
        aria-label="Discovery preferences"
      >
        {settingFields.map((spec) => (
          <PreferenceSetting
            key={spec.key}
            spec={spec}
            settings={settings.data}
          />
        ))}
      </section>
      <section className="discovery-group grid gap-3">
        <h3>Taste</h3>
        <div className="mt-5 grid gap-5 sm:grid-cols-2">
          <TasteField
            name="more_of"
            label="More of"
            placeholder="Deep, percussive house"
            value={settings.data.more_of || ""}
          />
          <TasteField
            name="less_of"
            label="Less of"
            placeholder="Big vocal hooks and familiar remakes"
            value={settings.data.less_of || ""}
          />
        </div>
        {settings.data.taste_model !== "artist" &&
          status.data?.judge &&
          !(status.data.judge.enabled && status.data.judge.ready) && (
            <p className="mt-4 text-sm text-muted-foreground">
              Connect music assessment in Connections to use these preferences.
            </p>
          )}
        <p className="text-sm text-muted-foreground">
          {settings.data.taste_model === "artist"
            ? "These directions are saved for your other taste modes. Producer and Selector affinities guide your current recommendations."
            : "Optional. Your collection and reviews already guide your recommendations."}
        </p>
      </section>
    </>
  );
}

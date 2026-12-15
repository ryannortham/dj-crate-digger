import { useMedia } from "@/hooks/use-media";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@tanstack/react-query";
import { api, json } from "@/lib/api";
import { flushDrafts } from "@/lib/autosave";
import type { Integration, Settings, SettingValue } from "@/lib/types";
import {
  settingFields,
  setsPerSearchSetting,
  type SettingSpec,
} from "@/lib/settings";
import { saveConnectionField } from "@/lib/connections";
import { useAutosave } from "@/hooks/use-autosave";
import { SettingChoices } from "@/components/setting-choices";
import { ButtonGroup } from "@/components/ui/button-group";
import { Field, FieldGroup } from "@/components/ui/field";
import { Failure, Loading, SaveFeedback } from "@/components/shared";
import { LoadingTransition } from "@/components/loading-transition";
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
  value,
  saveValue,
  draftKey = `setting/${spec.key}`,
}: {
  spec: SettingSpec;
  value: SettingValue;
  saveValue: (value: SettingValue) => Promise<SettingValue>;
  draftKey?: string;
}) {
  const compact = useMedia("(max-width: 600px)");
  const draft = useAutosave(draftKey, value, saveValue);
  const nearest = spec.options.reduce((best, option) =>
    Math.abs(option[0] - Number(draft.value)) <
    Math.abs(best[0] - Number(draft.value))
      ? option
      : best,
  );
  const choose = (value: number) => {
    if (Number(draft.value) !== value) {
      draft.edit(value);
      void draft.flush();
    }
  };
  return (
    <Field
      className="discovery-group"
      data-setting={spec.key}
      aria-busy={draft.saving}
    >
      <h2 className="text-lg font-semibold" id={`label-${spec.key}`}>
        {spec.label}
      </h2>
      {compact && spec.key === "popularity_preference" ? (
        <Select
          value={String(nearest[0])}
          onValueChange={(value) => choose(Number(value))}
        >
          <SelectTrigger
            aria-labelledby={`label-${spec.key}`}
            aria-describedby={`effect-${spec.key}`}
            className="min-h-11 w-full"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {spec.options.map(([value, label]) => (
              <SelectItem
                className="min-h-11"
                value={String(value)}
                key={value}
              >
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : (
        <SettingChoices
          aria-labelledby={`label-${spec.key}`}
          aria-describedby={`effect-${spec.key}`}
          value={nearest[0]}
          options={spec.options.map(
            ([value, label]) => [value, label] as const,
          )}
          onValueChange={choose}
        />
      )}
      <SettingDescription spec={spec} selected={nearest[0]} />
      {draft.error && (
        <SaveFeedback
          {...draft}
          saving={false}
          retry={() => void draft.flush()}
        />
      )}
    </Field>
  );
}
function SettingDescription({
  spec,
  selected,
}: {
  spec: SettingSpec;
  selected?: number;
}) {
  return (
    <div
      id={`effect-${spec.key}`}
      className="setting-effects text-sm text-muted-foreground"
      aria-live="polite"
      aria-atomic="true"
    >
      {spec.options.map(([value, , description]) => (
        <span
          key={value}
          className={value === selected ? "setting-effect" : undefined}
          aria-hidden={value !== selected}
        >
          {description}
        </span>
      ))}
    </div>
  );
}
function SettingSkeleton({ spec }: { spec: SettingSpec }) {
  return (
    <Field className="discovery-group">
      <h2 className="text-lg font-semibold">{spec.label}</h2>
      <ButtonGroup className="setting-choices setting-choices-loading">
        {spec.options.map(([value, label]) => (
          <Skeleton
            key={value}
            className="setting-choice inline-flex items-center justify-center border border-transparent font-medium"
          >
            <span className="invisible">{label}</span>
          </Skeleton>
        ))}
      </ButtonGroup>
      <SettingDescription spec={spec} />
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
  const integrations = useQuery({
    queryKey: ["integrations"],
    queryFn: async () => {
      await flushDrafts("connection/");
      return api<Integration[]>("/api/integrations");
    },
    staleTime: 0,
  });
  const searchSettings = (integrations.data ?? []).flatMap((integration) => {
    const field =
      integration.kind === "source"
        ? integration.fields?.find(
            (field) => field.key === setsPerSearchSetting.key,
          )
        : undefined;
    return field ? [{ integration, field }] : [];
  });
  if (settings.error && integrations.error)
    return (
      <Failure
        error={settings.error}
        retry={() => {
          void settings.refetch();
          void integrations.refetch();
        }}
      />
    );
  return (
    <LoadingTransition
      page
      loading={settings.isPending && integrations.isPending}
      fallback={
        <Loading text="Loading settings…">
          <FieldGroup className="discovery-settings">
            {[setsPerSearchSetting, ...settingFields].map((spec) => (
              <SettingSkeleton key={spec.key} spec={spec} />
            ))}
          </FieldGroup>
        </Loading>
      }
    >
      <FieldGroup className="discovery-settings">
        <LoadingTransition
          loading={integrations.isPending}
          fallback={
            <Loading text="Loading source settings…">
              <SettingSkeleton spec={setsPerSearchSetting} />
            </Loading>
          }
        >
          {integrations.error ? (
            <Failure
              error={integrations.error}
              retry={() => void integrations.refetch()}
            />
          ) : (
            searchSettings.map(({ integration, field }) => (
              <PreferenceSetting
                key={`${integration.name}/${field.key}`}
                spec={{
                  ...setsPerSearchSetting,
                  key: `${integration.name}-${field.key}`,
                }}
                value={field.value}
                draftKey={`connection/${integration.kind}/${integration.name}/${field.key}`}
                saveValue={(value) =>
                  saveConnectionField(integration, field, value)
                }
              />
            ))
          )}
        </LoadingTransition>
        <LoadingTransition
          loading={settings.isPending}
          fallback={
            <Loading text="Loading settings…">
              <div className="flex flex-col gap-7">
                {settingFields.map((spec) => (
                  <SettingSkeleton key={spec.key} spec={spec} />
                ))}
              </div>
            </Loading>
          }
        >
          {settings.error ? (
            <Failure
              error={settings.error}
              retry={() => void settings.refetch()}
            />
          ) : (
            <div className="flex flex-col gap-7">
              {settingFields.map((spec) => (
                <PreferenceSetting
                  key={spec.key}
                  spec={spec}
                  value={settings.data?.[spec.key] ?? spec.default}
                  saveValue={(value) => save(spec.key, value)}
                />
              ))}
            </div>
          )}
        </LoadingTransition>
      </FieldGroup>
    </LoadingTransition>
  );
}

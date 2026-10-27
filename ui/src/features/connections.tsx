import { Skeleton } from "@/components/ui/skeleton";
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AudioLines,
  Disc3,
  Headphones,
  Radio,
  CheckCircle2,
  CircleAlert,
} from "lucide-react";
import { api, json, queryClient } from "@/lib/api";
import { flushDrafts, serialise } from "@/lib/autosave";
import type {
  Check,
  ConnectionField,
  Integration,
  SettingValue,
} from "@/lib/types";
import { useAutosave } from "@/hooks/use-autosave";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Field,
  FieldContent,
  FieldLabel,
  FieldDescription,
} from "@/components/ui/field";
import { Switch } from "@/components/ui/switch";
import { Choice, Failure, Loading, SaveFeedback } from "@/components/shared";
import { RunProgress, useRuns } from "./runs";

const keyOf = (item: Integration) => `${item.kind}/${item.name}`;
async function saveField(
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
function ConnectionControl({
  integration,
  field,
  invalidate,
}: {
  integration: Integration;
  field: ConnectionField;
  invalidate: () => void;
}) {
  const id = `connection-${keyOf(integration)}-${field.key}`.replaceAll(
    /[/.]/g,
    "-",
  );
  const draft = useAutosave(
    `connection/${keyOf(integration)}/${field.key}`,
    field.value,
    (value) => saveField(integration, field, value),
  );
  const edit = (value: SettingValue, immediate = false) => {
    invalidate();
    draft.edit(value, field.type === "password" ? null : 700);
    if (immediate) void draft.flush();
  };
  const toggle = field.type === "boolean";
  const description = field.help ? `${id}-help` : undefined;
  return (
    <Field
      orientation={toggle ? "horizontal" : "vertical"}
      className={`connection-field ${toggle ? "connection-field-toggle" : ""}`}
      aria-busy={draft.saving}
      data-disabled={field.readonly}
    >
      <FieldContent className="gap-1">
        <FieldLabel htmlFor={id}>{field.label}</FieldLabel>
        {field.help && (
          <FieldDescription id={`${id}-help`}>{field.help}</FieldDescription>
        )}
      </FieldContent>
      {toggle ? (
        <Switch
          id={id}
          checked={!!draft.value}
          onCheckedChange={(value) => edit(value, true)}
          disabled={field.readonly}
          aria-describedby={description}
          aria-invalid={!!draft.error}
        />
      ) : field.type === "select" ? (
        <Choice
          id={id}
          label={field.label}
          value={String(draft.value)}
          options={(field.choices || []).map((value) => [value, value])}
          onChange={(value) => edit(value, true)}
          disabled={field.readonly}
          aria-describedby={description}
          aria-invalid={!!draft.error}
        />
      ) : (
        <Input
          id={id}
          aria-describedby={description}
          type={
            field.type === "password"
              ? "password"
              : ["integer", "number"].includes(field.type)
                ? "number"
                : "text"
          }
          step={field.type === "integer" ? 1 : "any"}
          min={field.minimum}
          max={field.maximum}
          required={field.type !== "password"}
          disabled={field.readonly}
          autoComplete={field.type === "password" ? "new-password" : undefined}
          placeholder={
            field.type === "password"
              ? field.configured
                ? "Credential saved · enter a replacement"
                : `Enter ${field.label.toLocaleLowerCase()}`
              : undefined
          }
          value={String(draft.value)}
          aria-invalid={!!draft.error}
          onChange={(event) =>
            edit(
              ["integer", "number"].includes(field.type) &&
                event.target.value !== ""
                ? Number(event.target.value)
                : event.target.value,
            )
          }
          onBlur={() => void draft.flush()}
          onKeyDown={(event) => {
            if (event.key === "Enter") void draft.flush();
          }}
        />
      )}
      <SaveFeedback
        saving={draft.saving}
        error={draft.error}
        retry={() => void draft.flush()}
        label={`Retry ${field.label} for ${integration.label}`}
      />
    </Field>
  );
}
function Connection({ integration }: { integration: Integration }) {
  const [result, setResult] = useState<Check | null>(null),
    [testing, setTesting] = useState(false);
  const revision = useRef(0);
  const { start, busy, run, error } = useRuns();
  const [connecting, setConnecting] = useState(false);
  const loginHere =
    run?.kind === "integrations-login" &&
    (run.params?.name === integration.name ||
      (connecting && !run.params?.name));
  const invalidate = () => {
    revision.current++;
    setResult(null);
  };
  async function check() {
    if (testing) return;
    setTesting(true);
    setResult(null);
    try {
      if (!(await flushDrafts(`connection/${keyOf(integration)}/`))) return;
      const version = revision.current;
      const value = await serialise(() =>
        api<Check>(`/api/integrations/${keyOf(integration)}/check`, {
          method: "POST",
        }),
      );
      if (version === revision.current) {
        setResult(value);
        void queryClient.invalidateQueries({ queryKey: ["integrations"] });
      }
    } catch (error) {
      setResult({ status: "failed", message: (error as Error).message });
    } finally {
      setTesting(false);
    }
  }
  const Icon =
    {
      collection: Disc3,
      judge: AudioLines,
      source: Radio,
      provider: Headphones,
    }[integration.kind] || Headphones;
  return (
    <AccordionItem value={keyOf(integration)} className="connection-editor">
      <AccordionTrigger
        aria-label={`Configure ${integration.label}`}
        className="px-5 hover:no-underline"
      >
        <span className="flex items-center gap-4 text-left">
          <span className="rounded-lg bg-muted p-2.5 text-primary">
            <Icon className="size-5" />
          </span>
          <span className="space-y-1">
            <strong className="block font-medium">{integration.label}</strong>
            <span className="hidden text-sm font-normal text-muted-foreground sm:block">
              {integration.description}
            </span>
          </span>
        </span>
      </AccordionTrigger>
      <AccordionContent className="px-5">
        <div className="space-y-6 pt-5">
          {integration.connection?.features && (
            <div
              className="space-y-3"
              aria-label={`${integration.label} capabilities`}
            >
              <p className="text-sm font-medium">
                {integration.connection.connected
                  ? "Connected"
                  : "Not connected"}
              </p>
              <dl className="grid gap-2 text-sm">
                {integration.connection.features.map((feature) => (
                  <div
                    key={feature.label}
                    className="flex flex-wrap justify-between gap-x-4 gap-y-1"
                    title={feature.detail}
                  >
                    <dt>{feature.label}</dt>
                    <dd className="text-muted-foreground">
                      {feature.status === "verified"
                        ? "Verified"
                        : feature.status === "unsupported"
                          ? "Not supported"
                          : "Access unverified"}
                      {feature.detail && (
                        <span className="block max-w-sm text-xs">
                          {feature.detail}
                        </span>
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          )}
          {!!integration.hints?.length && (
            <div
              className="space-y-2 text-sm text-muted-foreground"
              role="status"
            >
              {integration.hints.map((hint) => (
                <p key={hint}>{hint}</p>
              ))}
            </div>
          )}
          {integration.fields?.map((field) => (
            <ConnectionControl
              key={field.key}
              integration={integration}
              field={field}
              invalidate={invalidate}
            />
          ))}
          <div className="space-y-3 pt-5">
            <div className="flex flex-wrap gap-2">
              {integration.capabilities?.includes("login") &&
                integration.enabled && (
                  <Button
                    variant="outline"
                    disabled={busy || testing}
                    onClick={async () => {
                      if (
                        await flushDrafts(`connection/${keyOf(integration)}/`)
                      ) {
                        invalidate();
                        setConnecting(true);
                        void start("integrations-login", {
                          name: integration.name,
                        });
                      }
                    }}
                  >
                    {integration.login_label
                      ? integration.connection?.connected
                        ? `Reconnect ${integration.label}`
                        : integration.login_label
                      : `Sign in to ${integration.label}`}
                  </Button>
                )}
              <Button
                variant="outline"
                disabled={!integration.enabled || testing || busy}
                aria-label={`Test ${integration.label} connection`}
                onClick={() => void check()}
              >
                {testing ? "Testing…" : "Test connection"}
              </Button>
            </div>
            <p className="text-sm text-muted-foreground">
              {integration.check_description ||
                "Checks access using your saved settings."}
            </p>
            {loginHere && busy && !error && <RunProgress />}
            {result && (
              <div
                className={`connection-result flex gap-3 rounded-md border p-3 ${result.status === "failed" ? "border-destructive/40" : "border-emerald-600/30"}`}
                role="status"
              >
                {result.status === "done" ? (
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" />
                ) : (
                  <CircleAlert className="mt-0.5 size-4 shrink-0 text-destructive" />
                )}
                <div>
                  <strong>
                    {result.status === "done"
                      ? "Test passed"
                      : "Connection failed"}
                  </strong>
                  <p className="mt-1 text-muted-foreground">{result.message}</p>
                </div>
              </div>
            )}
          </div>
        </div>
      </AccordionContent>
    </AccordionItem>
  );
}
const groups = [
  [
    "collection",
    "Your collection",
    "The rekordbox database that records the tracks you own.",
  ],
  ["judge", "Music assessment", "Match discoveries to your taste."],
  [
    "source",
    "Tracklist discovery",
    "Choose where to find what DJs are playing.",
  ],
  ["provider", "Listening", "Connect the services you listen with."],
];
const expanded = new Set<string>();
export function Connections() {
  const query = useQuery({
    queryKey: ["integrations"],
    queryFn: async () => {
      await flushDrafts("connection/");
      return api<Integration[]>("/api/integrations");
    },
    staleTime: 0,
  });
  return (
    <div className="connections-list">
      {query.isPending ? (
        <Loading text="Loading connections…">
          {groups.map(([kind, title, help]) => (
            <section key={kind} className="connection-group">
              <div>
                <h3>{title}</h3>
                <p className="mt-2 text-sm text-muted-foreground">{help}</p>
              </div>
              <div className="rounded-xl border bg-card">
                <div className="connection-editor flex items-center gap-4 px-5 py-4">
                  <Skeleton className="size-10 shrink-0 rounded-lg" />
                  <div className="flex-1 space-y-2 min-w-0">
                    <Skeleton className="h-5 w-32 max-w-full" />
                    <Skeleton className="hidden h-5 w-2/3 sm:block" />
                  </div>
                  <Skeleton className="size-4" />
                </div>
              </div>
            </section>
          ))}
        </Loading>
      ) : query.error ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        <>
          {query.data.some((item) => !item.fields) && (
            <Failure error="Connection settings are unavailable. Restart the Crate Digger server, then refresh this page." />
          )}
          {groups.map(([kind, title, help]) => {
            const rows = query.data.filter(
              (item) =>
                item.kind === kind || (!item.kind && kind === "provider"),
            );
            return rows.length ? (
              <section key={kind} className="connection-group">
                <div>
                  <h3>{title}</h3>
                  <p className="mt-2 text-sm text-muted-foreground">{help}</p>
                </div>
                <Accordion
                  type="multiple"
                  defaultValue={[...expanded]}
                  onValueChange={(values) => {
                    for (const row of rows) expanded.delete(keyOf(row));
                    values.forEach((value) => expanded.add(value));
                  }}
                  className="rounded-xl border bg-card"
                >
                  {rows.map((item) => (
                    <Connection key={keyOf(item)} integration={item} />
                  ))}
                </Accordion>
              </section>
            ) : null;
          })}
        </>
      )}
    </div>
  );
}

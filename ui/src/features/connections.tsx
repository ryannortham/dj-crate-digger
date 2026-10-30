import { FolderPicker } from "@/components/folder-picker";
import { ConnectionLogo } from "@/components/connection-logo";
import { Skeleton } from "@/components/ui/skeleton";
import { useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check as CheckIcon, CircleX, LoaderCircle, Plug } from "lucide-react";
import { api, queryClient } from "@/lib/api";
import { saveConnectionField } from "@/lib/connections";
import { flushDrafts, serialise } from "@/lib/autosave";
import type {
  Check,
  ConnectionField,
  Integration,
  SettingValue,
} from "@/lib/types";
import { useAutosave } from "@/hooks/use-autosave";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Field,
  FieldGroup,
  FieldSet,
  FieldContent,
  FieldLabel,
  FieldDescription,
} from "@/components/ui/field";
import { Switch } from "@/components/ui/switch";
import { Choice, Failure, Loading, SaveFeedback } from "@/components/shared";
import { RunProgress, useRuns } from "./runs";

const keyOf = (item: Integration) => `${item.kind}/${item.name}`;
function ConnectionControl({
  integration,
  field,
  invalidate,
  header = false,
  action,
  feedback,
}: {
  integration: Integration;
  field: ConnectionField;
  invalidate: () => void;
  header?: boolean;
  action?: ReactNode;
  feedback?: ReactNode;
}) {
  const id = `connection-${keyOf(integration)}-${field.key}`.replaceAll(
    /[/.]/g,
    "-",
  );
  const draft = useAutosave(
    `connection/${keyOf(integration)}/${field.key}`,
    field.value,
    (value) => saveConnectionField(integration, field, value),
  );
  const edit = (value: SettingValue, immediate = false) => {
    invalidate();
    draft.edit(value, field.type === "password" ? null : 700);
    if (immediate) void draft.flush();
  };
  const toggle = field.type === "boolean";
  const help = field.readonly ? field.help : undefined;
  const description = help ? `${id}-help` : undefined;
  return (
    <Field
      orientation={toggle ? "horizontal" : "vertical"}
      className={`connection-field ${header ? "connection-field-header" : toggle ? "connection-field-toggle" : ""}`}
      aria-busy={draft.saving}
      data-disabled={field.readonly}
    >
      {!header && (
        <FieldContent className="gap-1">
          <FieldLabel htmlFor={id}>{field.label}</FieldLabel>
          {help && (
            <FieldDescription id={`${id}-help`}>{help}</FieldDescription>
          )}
        </FieldContent>
      )}
      {toggle ? (
        <Switch
          id={id}
          aria-label={header ? `Enable ${integration.label}` : undefined}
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
        <div className="flex items-center gap-2">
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
            autoComplete={
              field.type === "password" ? "new-password" : undefined
            }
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
          {field.directory && (
            <FolderPicker
              integration={integration}
              field={field}
              onSelect={(path) => edit(path, true)}
            />
          )}
          {action}
        </div>
      )}
      {feedback}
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
    let version = revision.current;
    try {
      if (!(await flushDrafts(`connection/${keyOf(integration)}/`))) return;
      version = revision.current;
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
      if (version === revision.current)
        setResult({ status: "failed", message: (error as Error).message });
    } finally {
      setTesting(false);
    }
  }
  const renderCapabilities = () =>
    integration.connection?.features && (
      <div
        className="space-y-3"
        aria-label={`${integration.label} capabilities`}
      >
        <p className="text-sm font-medium">
          {integration.connection.connected ? "Connected" : "Not connected"}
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
              </dd>
            </div>
          ))}
        </dl>
      </div>
    );
  const renderConnectionActions = () => (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {integration.capabilities?.includes("login") && integration.enabled && (
          <Button
            variant="outline"
            disabled={busy || testing}
            onClick={() => {
              void (async () => {
                if (await flushDrafts(`connection/${keyOf(integration)}/`)) {
                  invalidate();
                  setConnecting(true);
                  void start("integrations-login", {
                    name: integration.name,
                  });
                }
              })();
            }}
          >
            {integration.login_label
              ? integration.connection?.connected
                ? `Reconnect ${integration.label}`
                : integration.login_label
              : `Sign in to ${integration.label}`}
          </Button>
        )}
      </div>
      {loginHere && busy && !error && <RunProgress />}
    </div>
  );
  return (
    <ConnectionForm
      integration={integration}
      result={result}
      testing={testing}
      disabled={!integration.enabled || testing || busy}
      invalidate={invalidate}
      onTest={() => void check()}
      capabilities={renderCapabilities()}
      actions={
        ((integration.capabilities?.includes("login") && integration.enabled) ||
          (loginHere && busy && !error)) &&
        renderConnectionActions()
      }
    />
  );
}
function ConnectionTestButton({
  integration,
  result,
  testing,
  disabled,
  testStatusId,
  onTest,
}: {
  integration: Integration;
  result: Check | null;
  testing: boolean;
  disabled: boolean;
  testStatusId: string;
  onTest: () => void;
}) {
  return (
    <Button
      tooltip={
        testing
          ? "Testing connection…"
          : result?.status === "done"
            ? `${result.message} Test again.`
            : "Test connection"
      }

      variant="ghost"
      size="icon"
      className="shrink-0"
      disabled={disabled}
      aria-label={`Test ${integration.label} connection`}
      aria-busy={testing}
      aria-describedby={result ? testStatusId : undefined}
      data-test-status={testing ? "testing" : result?.status || "idle"}
      onClick={onTest}
    >
      {testing ? (
        <LoaderCircle className="size-4 motion-safe:animate-spin" />
      ) : result?.status === "done" ? (
        <CheckIcon className="size-4 text-emerald-500" />
      ) : result?.status === "failed" ? (
        <CircleX className="size-4 text-destructive" />
      ) : (
        <Plug className="size-4" />
      )}
    </Button>
  );
}
function ConnectionTestStatus({
  result,
  testing,
  testStatusId,
}: {
  result: Check | null;
  testing: boolean;
  testStatusId: string;
}) {
  return (
    <span
      id={result?.status === "done" ? testStatusId : undefined}
      className="sr-only"
      role="status"
    >
      {testing
        ? "Testing connection…"
        : result?.status === "done"
          ? result.message
          : ""}
    </span>
  );
}
function ConnectionForm({
  integration,
  result,
  testing,
  disabled,
  invalidate,
  onTest,
  capabilities,
  actions,
}: {
  integration: Integration;
  result: Check | null;
  testing: boolean;
  disabled: boolean;
  invalidate: () => void;
  onTest: () => void;
  capabilities: ReactNode;
  actions: ReactNode;
}) {
  const headingId = `connection-heading-${integration.kind}-${integration.name}`;
  const enabled = integration.fields?.find((field) => field.key === "enabled");
  const fields =
    integration.fields?.filter((field) => field.key !== "enabled") || [];
  const inlineTest = integration.kind === "collection" && fields.length === 1;
  const testStatusId = `${headingId}-test-status`;
  const testButton = (
    <ConnectionTestButton
      integration={integration}
      result={result}
      testing={testing}
      disabled={disabled}
      testStatusId={testStatusId}
      onTest={onTest}
    />
  );
  const failure = result?.status === "failed" && (
    <p
      id={testStatusId}
      className="connection-result text-sm text-destructive"
      role="alert"
    >
      {result.message}
    </p>
  );
  return (
    <FieldSet className="connection-editor" aria-labelledby={headingId}>
      <div className="flex items-center justify-between gap-4">
        <h3
          id={headingId}
          className="flex min-w-0 items-center gap-3 text-lg font-semibold"
        >
          <ConnectionLogo name={integration.name} />
          {integration.label}
        </h3>
        <div className="flex shrink-0 items-center gap-3">
          {!inlineTest && testButton}
          {enabled && (
            <ConnectionControl
              integration={integration}
              field={enabled}
              invalidate={invalidate}
              header
            />
          )}
        </div>
      </div>
      <FieldGroup>
        {!inlineTest && failure}
        {capabilities}
        {fields.map((field) => (
          <ConnectionControl
            key={field.key}
            integration={integration}
            field={field}
            invalidate={invalidate}
            action={inlineTest ? testButton : undefined}
            feedback={inlineTest ? failure : undefined}
          />
        ))}
        {actions}
      </FieldGroup>
      <ConnectionTestStatus
        result={result}
        testing={testing}
        testStatusId={testStatusId}
      />
    </FieldSet>
  );
}
const kinds = ["collection", "judge", "provider"];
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
          {kinds.map((kind) => (
            <div
              key={kind}
              className="connection-section space-y-7"
              aria-hidden="true"
            >
              <div className="flex items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                  <Skeleton className="size-6" />
                  <Skeleton className="h-7 w-32" />
                </div>
                <Skeleton className="h-5 w-8 rounded-full" />
              </div>
              <div className="space-y-3">
                <Skeleton className="h-5 w-32" />
                <Skeleton className="h-9 w-full" />
              </div>
            </div>
          ))}
        </Loading>
      ) : query.error ? (
        <Failure error={query.error} retry={() => void query.refetch()} />
      ) : (
        <>
          {query.data.some(
            (item) => item.kind !== "source" && !item.fields,
          ) && (
            <Failure error="Connection settings are unavailable. Restart the Crate Digger server, then refresh this page." />
          )}
          {kinds.flatMap((kind) =>
            query.data
              .filter(
                (item) =>
                  item.kind === kind || (!item.kind && kind === "provider"),
              )
              .map((item) => (
                <div className="connection-section" key={keyOf(item)}>
                  <Connection integration={item} />
                </div>
              )),
          )}
        </>
      )}
    </div>
  );
}

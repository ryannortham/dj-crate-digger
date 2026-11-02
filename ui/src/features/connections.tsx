import { FolderPicker } from "@/components/folder-picker";
import { ConnectionLogo } from "@/components/connection-logo";
import { Skeleton } from "@/components/ui/skeleton";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check as CheckIcon, CircleX, LoaderCircle, Plug } from "lucide-react";
import { api, queryClient } from "@/lib/api";
import { saveConnectionField } from "@/lib/connections";
import { connectionToastMessage } from "@/lib/format";
import { flushDrafts, serialise } from "@/lib/autosave";
import type {
  Check,
  ConnectionField,
  Integration,
  SettingValue,
  Settings,
} from "@/lib/types";
import { useAutosave } from "@/hooks/use-autosave";
import { Button } from "@/components/ui/button";
import { toast } from "@/components/ui/toast";
import { Input } from "@/components/ui/input";
import { TextInputGroup } from "@/components/text-input-group";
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
import { useRuns } from "./runs";

const keyOf = (item: Integration) => `${item.kind}/${item.name}`;
function passwordPlaceholder(field: ConnectionField) {
  if (field.type !== "password") return undefined;
  return field.configured
    ? "••••••••"
    : `Enter ${field.label.toLocaleLowerCase()}`;
}

function ConnectionControl({
  integration,
  field,
  invalidate,
  header = false,
  action,
}: {
  integration: Integration;
  field: ConnectionField;
  invalidate: () => void;
  header?: boolean;
  action?: ReactNode;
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
  const { isConnectionBusy } = useRuns();
  const disabled = field.readonly || isConnectionBusy(integration.name);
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
          disabled={disabled}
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
          disabled={disabled}
          aria-describedby={description}
          aria-invalid={!!draft.error}
        />
      ) : (
        <div className="flex min-w-0 items-center gap-2">
          <TextInputGroup>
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
              disabled={disabled}
              autoComplete={
                field.type === "password" ? "new-password" : undefined
              }
              placeholder={passwordPlaceholder(field)}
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
          </TextInputGroup>
          {action}
        </div>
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
  const canSignIn = integration.capabilities?.includes("login") ?? false;
  useEffect(() => {
    if (!result) return;
    const success = result.status === "done";
    const id = toast.add({
      id: `connection-check:${integration.kind}/${integration.name}`,
      description: connectionToastMessage(
        integration.label,
        result.status,
        result.message,
        canSignIn,
      ),
      type: success ? "success" : "error",
      priority: success ? "low" : "high",
      timeout: success ? 5000 : 0,
    });
    return () => toast.close(id);
  }, [
    result,
    integration.label,
    integration.kind,
    integration.name,
    canSignIn,
  ]);
  const revision = useRef(0);
  const { start, isConnectionBusy, connectionPhase } = useRuns();
  const busy = isConnectionBusy(integration.name);
  const [connecting, setConnecting] = useState(false);
  const phase = connectionPhase(integration.name);
  const buttonText =
    phase === "cancelling"
      ? "Cancelling…"
      : phase === "checking" || testing
        ? "Checking…"
        : connecting || busy
          ? "Signing in…"
          : integration.connection?.connected
            ? "Reconnect"
            : "Sign in";
  const buttonLabel =
    buttonText === "Sign in"
      ? `Sign in to ${integration.label}`
      : buttonText === "Reconnect"
        ? `Reconnect ${integration.label}`
        : buttonText === "Signing in…"
          ? `Signing in to ${integration.label}…`
          : `${buttonText.replace("…", "")} ${integration.label}…`;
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
  const renderConnectionActions = (testButton: ReactNode) => (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {integration.capabilities?.includes("login") && (
          <Button
            variant="outline"
            className="connection-sign-in"
            aria-label={buttonLabel}
            disabled={!integration.enabled || busy || testing || connecting}
            onClick={() => {
              // Reserve the tab during the click, before autosave or network requests.
              const popup = integration.login_browser
                ? window.open("about:blank", "_blank")
                : undefined;
              if (popup) popup.opener = null;
              setConnecting(true);
              void (async () => {
                try {
                  if (
                    !(await flushDrafts(`connection/${keyOf(integration)}/`))
                  ) {
                    popup?.close();
                    return;
                  }
                  invalidate();
                  await start(
                    "integrations-login",
                    { name: integration.name },
                    {
                      label: integration.label,
                      name: integration.name,
                      kind: integration.kind,
                      popup,
                    },
                  );
                } finally {
                  setConnecting(false);
                }
              })();
            }}
          >
            {(connecting || busy || testing) && (
              <LoaderCircle className="size-4 motion-safe:animate-spin" />
            )}
            {buttonText}
          </Button>
        )}
        {testButton}
      </div>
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
      renderActions={renderConnectionActions}
    />
  );
}
function ConnectionTestButton({
  integration,
  result,
  testing,
  disabled,
  onTest,
}: {
  integration: Integration;
  result: Check | null;
  testing: boolean;
  disabled: boolean;
  onTest: () => void;
}) {
  return (
    <Button
      tooltip={testing ? "Testing connection…" : "Test connection"}
      variant="ghost"
      size="icon"
      className="shrink-0"
      disabled={disabled}
      aria-label={`Test ${integration.label} connection`}
      aria-busy={testing}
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
function ConnectionForm({
  integration,
  result,
  testing,
  disabled,
  invalidate,
  onTest,
  renderActions,
}: {
  integration: Integration;
  result: Check | null;
  testing: boolean;
  disabled: boolean;
  invalidate: () => void;
  onTest: () => void;
  renderActions: (testButton: ReactNode) => ReactNode;
}) {
  const headingId = `connection-heading-${integration.kind}-${integration.name}`;
  const enabled = integration.fields?.find((field) => field.key === "enabled");
  const fields =
    integration.fields?.filter(
      (field) =>
        field.key !== "enabled" &&
        (integration.kind !== "judge" || field.type === "password"),
    ) || [];
  const inlineTest =
    ["collection", "judge"].includes(integration.kind) && fields.length === 1;
  const testButton = (
    <ConnectionTestButton
      integration={integration}
      result={result}
      testing={testing}
      disabled={disabled}
      onTest={onTest}
    />
  );
  return (
    <FieldSet className="connection-editor" aria-labelledby={headingId}>
      <div className="flex items-center gap-4">
        {enabled && (
          <ConnectionControl
            integration={integration}
            field={enabled}
            invalidate={invalidate}
            header
          />
        )}
        <h3
          id={headingId}
          className="flex min-w-0 items-center gap-3 text-lg font-semibold"
        >
          <ConnectionLogo name={integration.name} />
          {integration.label}
        </h3>
      </div>
      <FieldGroup>
        {fields.map((field) => (
          <ConnectionControl
            key={field.key}
            integration={integration}
            field={field}
            invalidate={invalidate}
            action={inlineTest ? testButton : undefined}
          />
        ))}
        {!inlineTest && renderActions(testButton)}
      </FieldGroup>
    </FieldSet>
  );
}
const kinds = ["collection", "judge", "provider"];
export function Connections() {
  const query = useQuery({
    queryKey: ["integrations"],
    queryFn: async () => {
      await flushDrafts("connection/");
      const [integrations, settings] = await Promise.all([
        api<Integration[]>("/api/integrations"),
        api<Settings>("/api/settings"),
      ]);
      return integrations.map((integration): Integration => {
        if (integration.kind !== "judge" || !integration.fields)
          return integration;
        const enabled =
          integration.enabled &&
          Boolean(
            settings.judge_enabled ??
            integration.fields.some(
              (field) => field.type === "password" && field.configured,
            ),
          );
        return {
          ...integration,
          enabled,
          fields: [
            {
              key: "enabled",
              label: "Use this connection",
              type: "boolean",
              value: enabled,
            },
            ...integration.fields,
          ],
        };
      });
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

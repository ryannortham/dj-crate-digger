import { MobilePanel } from "@/components/screen";
import { LoadingTransition } from "@/components/loading-transition";
import {
  SettingsTrigger,
  useSettingsDisclosure,
} from "@/components/settings-disclosure";
import { FolderPicker, RevealFolderTrigger } from "@/components/folder-picker";
import { CollectionHosts } from "@/features/collection-hosts";
import { SetupChecklist, useSetup } from "@/components/setup";
import { ConnectionLogo } from "@/components/connection-logo";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Check as CheckIcon,
  CircleX,
  Download,
  LoaderCircle,
  Plug,
} from "lucide-react";
import { api, queryClient } from "@/lib/api";
import { saveConnectionField } from "@/lib/connections";
import { conciseErrorMessage, connectionToastMessage } from "@/lib/format";
import { flushDrafts, serialise } from "@/lib/autosave";
import type {
  Check,
  ConnectionField,
  Integration,
  SettingValue,
  Settings,
} from "@/lib/types";
import { useAutosave } from "@/hooks/use-autosave";
import { Badge } from "@/components/ui/badge";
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
import { SettingChoices } from "@/components/setting-choices";
import {
  Choice,
  Failure,
  ListLoading,
  SaveFeedback,
} from "@/components/shared";
import { useMobile } from "@/hooks/use-mobile";
import { useRuns } from "./runs";
import { McpKey } from "./mcp-key";

const keyOf = (item: Integration) => `${item.kind}/${item.name}`;
const headingFor = (item: Integration) =>
  `connection-heading-${item.kind}-${item.name}`;
function passwordPlaceholder(field: ConnectionField) {
  if (field.type !== "password") return undefined;
  return field.configured
    ? "••••••••"
    : `Enter ${field.label.toLocaleLowerCase()}`;
}

function connectionInputType(field: ConnectionField) {
  if (field.type === "password") return "password";
  return ["integer", "number"].includes(field.type) ? "number" : "text";
}
function connectionInputValue(field: ConnectionField, value: string) {
  return ["integer", "number"].includes(field.type) && value !== ""
    ? Number(value)
    : value;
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
          aria-label={
            ["enabled", "acquisition.enabled"].includes(field.key)
              ? `Enable ${integration.label}`
              : undefined
          }
          checked={!!draft.value}
          onCheckedChange={(value) => edit(value, true)}
          disabled={disabled}
          aria-describedby={description}
          aria-invalid={!!draft.error}
        />
      ) : field.type === "choice" ? (
        <SettingChoices
          id={id}
          aria-label={field.label}
          aria-describedby={description}
          aria-invalid={!!draft.error}
          disabled={disabled}
          value={Number(draft.value)}
          options={field.options}
          multiline
          onValueChange={(value) => edit(value, true)}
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
        <div className="connection-input flex min-w-0 items-center gap-2">
          <TextInputGroup>
            <Input
              id={id}
              aria-describedby={description}
              type={connectionInputType(field)}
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
                edit(connectionInputValue(field, event.target.value))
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
function useConnectionCheck(
  integrations: Integration[],
  label: string,
  canSignIn = false,
) {
  const [result, setResult] = useState<Check | null>(null),
    [testing, setTesting] = useState(false);
  const checkId = integrations.map(keyOf).join("+");
  const combined = integrations.length > 1;
  useEffect(() => {
    if (!result) return;
    const success = result.status === "done";
    const id = toast.add({
      id: `connection-check:${checkId}`,
      description: combined
        ? conciseErrorMessage(
            `${label}: ${result.message}`,
            success ? `${label} connected` : `Couldn’t connect to ${label}`,
          )
        : connectionToastMessage(
            label,
            result.status,
            result.message,
            canSignIn,
          ),
      type: success ? "success" : "error",
      priority: success ? "low" : "high",
      timeout: success ? 5000 : 0,
    });
    return () => toast.close(id);
  }, [result, label, checkId, canSignIn, combined]);
  const revision = useRef(0);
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
      const saved = await Promise.all(
        integrations.map((item) => flushDrafts(`connection/${keyOf(item)}/`)),
      );
      if (!saved.every(Boolean)) return;
      version = revision.current;
      const results = await serialise(() =>
        Promise.all(
          integrations.map((item) =>
            api<Check>(`/api/integrations/${keyOf(item)}/check`, {
              method: "POST",
            }),
          ),
        ),
      );
      const value = combineConnectionChecks(results);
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
  return { result, testing, invalidate, check };
}

function combineConnectionChecks(results: Check[]): Check {
  if (results.length === 1) return results[0];
  const failures = results.filter((result) => result.status !== "done");
  return {
    status: failures.length ? "failed" : "done",
    message: (failures.length ? failures : results)
      .map((result) => result.message)
      .join(" "),
  };
}

function Connection({ integration }: { integration: Integration }) {
  const canSignIn = integration.capabilities?.includes("login") ?? false;
  const { result, testing, invalidate, check } = useConnectionCheck(
    [integration],
    integration.label,
    canSignIn,
  );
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
      <span className="connection-test-label">Test connection</span>
    </Button>
  );
}
function ConnectionEditor({
  integration,
  enabled,
  invalidate,
  headingId,
  children,
}: {
  integration: Integration;
  enabled?: ConnectionField;
  invalidate: () => void;
  headingId: string;
  children: ReactNode;
}) {
  const compact = useMobile();
  const setup = useSetup(false);
  const defaultOpen = !!setup.data?.setup?.steps.some(
    (step) =>
      !step.configured &&
      step.kind === integration.kind &&
      step.name === integration.name,
  );
  const connected = integration.connection?.connected;
  const status = !integration.enabled
    ? "Off"
    : connected === undefined
      ? "Enabled"
      : connected
        ? "Connected"
        : integration.kind === "provider"
          ? "Signed out"
          : "Sign in needed";
  const icon =
    integration.kind === "downloader" ? (
      <Download className="size-6" />
    ) : (
      <ConnectionLogo name={integration.name} />
    );
  return (
    <ConnectionPanel
      label={integration.label}
      icon={icon}
      status={status}
      headingId={headingId}
      defaultOpen={defaultOpen}
      toggle={
        enabled && (
          <ConnectionControl
            integration={integration}
            field={enabled}
            invalidate={invalidate}
            header={!compact}
          />
        )
      }
    >
      {children}
    </ConnectionPanel>
  );
}

function ConnectionPanel({
  label,
  icon,
  status,
  headingId,
  defaultOpen = false,
  toggle,
  unmountOnClose = false,
  children,
}: {
  label: string;
  icon: ReactNode;
  status: string;
  headingId: string;
  defaultOpen?: boolean;
  toggle?: ReactNode;
  unmountOnClose?: boolean;
  children: ReactNode;
}) {
  const { compact, open, setExpanded } = useSettingsDisclosure(defaultOpen);
  return (
    <FieldSet className="connection-editor" aria-labelledby={headingId}>
      <div className="flex items-center gap-4">
        {!compact && toggle}
        <h3
          id={headingId}
          tabIndex={compact ? undefined : -1}
          aria-describedby={
            !compact && status ? `${headingId}-status` : undefined
          }
          className="flex min-w-0 scroll-mt-8 items-center gap-3 text-lg font-semibold"
          aria-label={compact ? label : undefined}
        >
          {compact ? (
            <SettingsTrigger
              variant="button"
              aria-label={`${label} settings`}
              open={open}
              controls={`${headingId}-fields`}
              onToggle={() => setExpanded(!open)}
              leading={icon}
              trailing={status}
            >
              {label}
            </SettingsTrigger>
          ) : (
            <>
              {icon}
              {label}
            </>
          )}
        </h3>
        {!compact && status && (
          <Badge id={`${headingId}-status`} variant="secondary">
            {status}
          </Badge>
        )}
      </div>
      <FieldGroup id={`${headingId}-fields`} hidden={!open}>
        {compact && toggle}
        <RevealFolderTrigger value={open ? null : () => setExpanded(true)}>
          {(open || !unmountOnClose) && children}
        </RevealFolderTrigger>
      </FieldGroup>
    </FieldSet>
  );
}

function McpConnection() {
  const compact = useMobile();
  return (
    <div className="connection-section">
      <ConnectionPanel
        label={compact ? "MCP" : "MCP API key"}
        icon={<ConnectionLogo name="mcp" />}
        status={compact ? "API key" : ""}
        headingId="mcp-connection-heading"
        unmountOnClose
      >
        <McpKey />
      </ConnectionPanel>
    </div>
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
  const headingId = headingFor(integration);
  const enabled = integration.fields?.find((field) => field.key === "enabled");
  const fields =
    integration.fields?.filter(
      (field) =>
        field.key !== "enabled" &&
        (integration.kind !== "judge" || field.type === "password"),
    ) || [];
  const compact = useMobile();
  const inlineTest =
    !compact &&
    ["collection", "judge"].includes(integration.kind) &&
    fields.length === 1;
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
    <ConnectionEditor
      integration={integration}
      enabled={enabled}
      invalidate={invalidate}
      headingId={headingId}
    >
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
    </ConnectionEditor>
  );
}
function DownloadConnections({
  downloader,
  importer,
  enabled,
}: {
  downloader: Integration;
  importer?: Integration;
  enabled: ConnectionField;
}) {
  const checks = useConnectionCheck(
    [downloader, importer].filter((item): item is Integration => !!item),
    "Downloads",
  );
  const { isConnectionBusy } = useRuns();
  const integration = {
    ...downloader,
    label: "Downloads",
    enabled: !!enabled.value,
  };
  const testButton = (
    <ConnectionTestButton
      integration={integration}
      result={checks.result}
      testing={checks.testing}
      disabled={
        !enabled.value ||
        checks.testing ||
        [downloader, importer].some(
          (item) => item && isConnectionBusy(item.name),
        )
      }
      onTest={() => void checks.check()}
    />
  );
  return (
    <div className="connection-section">
      <ConnectionEditor
        integration={integration}
        enabled={enabled}
        invalidate={checks.invalidate}
        headingId="downloads-connection-heading"
      >
        {[downloader, importer].flatMap((item) =>
          item
            ? (item.fields ?? [])
                .filter(
                  (field) =>
                    !["enabled", "acquisition.enabled"].includes(field.key),
                )
                .map((field) => (
                  <ConnectionControl
                    key={`${keyOf(item)}/${field.key}`}
                    integration={item}
                    field={field}
                    invalidate={checks.invalidate}
                    action={
                      item.kind === "importer" && field.directory
                        ? testButton
                        : undefined
                    }
                  />
                ))
            : [],
        )}
      </ConnectionEditor>
    </div>
  );
}

const kinds = ["collection", "judge", "provider"];

function withJudgeEnabled(
  integration: Integration,
  settings: Settings | undefined,
): Integration {
  if (integration.kind !== "judge" || !integration.fields) return integration;
  const fields = integration.fields.filter((field) => field.key !== "enabled");
  const enabled =
    integration.enabled &&
    Boolean(
      settings?.judge_enabled ??
      fields.some((field) => field.type === "password" && field.configured),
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
      ...fields,
    ],
  };
}

export function Connections() {
  const integrationsQuery = useQuery({
    queryKey: ["integrations"],
    queryFn: async () => {
      await flushDrafts("connection/");
      return api<Integration[]>("/api/integrations");
    },
    staleTime: 0,
  });
  const settingsQuery = useQuery({
    queryKey: ["settings"],
    queryFn: async () => {
      await flushDrafts("setting/");
      return api<Settings>("/api/settings");
    },
    staleTime: 0,
  });
  const compact = useMobile();
  const integrations = integrationsQuery.error
    ? []
    : (integrationsQuery.data ?? []);
  const editors = kinds.flatMap((kind) =>
    integrations.filter(
      (item) => !item.managed_by_host && (item.kind || "provider") === kind,
    ),
  );
  const select = (kind: string) =>
    integrations.find((item) => item.kind === kind && item.enabled) ??
    integrations.find((item) => item.kind === kind);
  const downloader = select("downloader");
  const enabled = downloader?.fields?.find(
    (field) => field.key === "acquisition.enabled",
  );
  const sections = [
    { id: "collection-hosts-heading", label: "Collection hosts" },
    ...editors
      .filter(
        (item) =>
          item.kind !== "judge" || !item.fields || settingsQuery.isSuccess,
      )
      .map((item) => ({ id: headingFor(item), label: item.label })),
    ...(enabled
      ? [{ id: "downloads-connection-heading", label: "Downloads" }]
      : []),
    { id: "mcp-connection-heading", label: "MCP API key" },
  ];
  return (
    <div className="connections-layout">
      {!compact && (
        <nav className="connection-jumps" aria-label="Connection sections">
          {sections.map(({ id, label }) => (
            <Button
              key={id}
              type="button"
              size="sm"
              variant="ghost"
              aria-label={`Go to ${label}`}
              aria-controls={id}
              onClick={() => {
                const heading = document.getElementById(id);
                heading?.focus({ preventScroll: true });
                heading?.scrollIntoView({ block: "start" });
              }}
            >
              {label}
            </Button>
          ))}
        </nav>
      )}
      <MobilePanel variant="stack" className="connections-list">
        <SetupChecklist />
        <CollectionHosts />
        <LoadingTransition
          loading={integrationsQuery.isPending}
          fallback={
            <MobilePanel variant="list" className="connection-section">
              <ListLoading label="Loading connections…" />
              <McpConnection />
            </MobilePanel>
          }
        >
          <MobilePanel variant="list" className="connection-section">
            {integrationsQuery.error ? (
              <Failure
                error={integrationsQuery.error}
                retry={() => void integrationsQuery.refetch()}
              />
            ) : (
              integrationsQuery.data && (
                <>
                  {integrationsQuery.data.some(
                    (item) => item.kind !== "source" && !item.fields,
                  ) && (
                    <Failure error="Connection settings are unavailable. Restart the Crate Digger server, then refresh this page." />
                  )}
                  {editors.map((item) => (
                    <div className="connection-section" key={keyOf(item)}>
                      {item.kind === "judge" && item.fields ? (
                        <LoadingTransition
                          loading={settingsQuery.isPending}
                          fallback={
                            <ListLoading
                              label={`Loading ${item.label} settings…`}
                            />
                          }
                        >
                          {settingsQuery.error ? (
                            <Failure
                              error={settingsQuery.error}
                              retry={() => void settingsQuery.refetch()}
                            />
                          ) : (
                            <Connection
                              integration={withJudgeEnabled(
                                item,
                                settingsQuery.data,
                              )}
                            />
                          )}
                        </LoadingTransition>
                      ) : (
                        <Connection integration={item} />
                      )}
                    </div>
                  ))}
                  {downloader && enabled && (
                    <DownloadConnections
                      downloader={downloader}
                      importer={select("importer")}
                      enabled={enabled}
                    />
                  )}
                </>
              )
            )}
            <McpConnection />
          </MobilePanel>
        </LoadingTransition>
      </MobilePanel>
    </div>
  );
}

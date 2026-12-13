import { MobilePanel } from "@/components/screen";
import { MobileRowContent } from "@/components/mobile-list-row";
import { useMobile } from "@/hooks/use-mobile";
import { useEffect, useState, type ReactNode } from "react";
import {
  KeyRound,
  LockKeyhole,
  MonitorSmartphone,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { authRequest, broadcastLogout, type AuthState } from "@/lib/auth";

function SecurityRow({
  title,
  icon: Icon,
  value,
  children,
}: {
  title: string;
  icon: LucideIcon;
  value?: string;
  children: ReactNode;
}) {
  const compact = useMobile();
  const icon = <Icon className="size-5 text-primary" aria-hidden="true" />;
  return (
    <AccordionItem value={title}>
      <AccordionTrigger
        className="min-w-0 items-center gap-3 px-1 text-base"
        aria-label={title}
        data-mobile-trigger
      >
        {compact ? (
          <MobileRowContent leading={icon} trailing={value}>
            {title}
          </MobileRowContent>
        ) : (
          <>
            <span className="flex shrink-0 items-center gap-3">
              {icon}
              {title}
            </span>
            <span className="min-w-0 flex-1 truncate text-right text-sm font-normal text-muted-foreground">
              {value}
            </span>
          </>
        )}
      </AccordionTrigger>
      <AccordionContent className="grid gap-3">{children}</AccordionContent>
    </AccordionItem>
  );
}

function ConfirmAction({
  trigger,
  title,
  description,
  action,
  onConfirm,
  disabled,
}: {
  trigger: string;
  title: string;
  description: string;
  action: string;
  onConfirm: () => void;
  disabled: boolean;
}) {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          disabled={disabled}
          onClick={(event) => {
            const form = event.currentTarget.form;
            if (form && !form.reportValidity()) event.preventDefault();
          }}
        >
          {trigger}
        </Button>
      </DialogTrigger>
      <DialogContent
        showCloseButton={false}
        className="security-confirm max-h-[90dvh] overflow-y-auto sm:max-w-sm"
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Cancel</Button>
          </DialogClose>
          <DialogClose asChild>
            <Button variant="destructive" onClick={onConfirm}>
              {action}
            </Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function Security() {
  const [owner, setOwner] = useState<AuthState>();
  const [username, setUsername] = useState<string>();
  const [password, setPassword] = useState("");
  const [current, setCurrent] = useState("");
  const [invalidPassword, setInvalidPassword] = useState(false);
  const [verifiedUntil, setVerifiedUntil] = useState(0);
  const [key, setKey] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    void authRequest<AuthState>("state")
      .then(setOwner)
      .catch((error: Error) => setMessage(error.message));
  }, []);
  useEffect(() => {
    if (!verifiedUntil) return;
    const timer = setTimeout(() => {
      setVerifiedUntil(0);
      setKey("");
    }, verifiedUntil - Date.now());
    return () => clearTimeout(timer);
  }, [verifiedUntil]);

  async function verifyPassword() {
    try {
      await authRequest("verify", { password: current });
    } catch (error) {
      if (
        !(error instanceof Error) ||
        error.message !== "Invalid credentials or setup code"
      )
        throw error;
      setInvalidPassword(true);
      return false;
    }
    setVerifiedUntil(Date.now() + 295_000);
    setCurrent("");
    return true;
  }

  async function run(work: () => Promise<void>, verify = true) {
    setBusy(true);
    setMessage("");
    try {
      if (verify && Date.now() >= verifiedUntil) {
        if (!(await verifyPassword())) return;
      }
      await work();
    } catch (e) {
      if (verify) {
        setVerifiedUntil(0);
        setKey("");
      }
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function logout(all: boolean) {
    await authRequest(all ? "logout-all" : "logout", {});
    broadcastLogout();
  }
  function accessKey(action: "rotate" | "reveal") {
    void run(async () => {
      const result = await authRequest<{ key: string }>(`key/${action}`, {});
      setKey(result.key);
    });
  }
  const feedback = message && <p role="status">{message}</p>;
  const verification = !verifiedUntil && (
    <Field className="gap-1.5" data-invalid={invalidPassword}>
      <FieldLabel htmlFor="current-password">Current password</FieldLabel>
      <Input
        id="current-password"
        type="password"
        autoComplete="current-password"
        required
        aria-invalid={invalidPassword}
        aria-describedby={
          invalidPassword ? "current-password-error" : undefined
        }
        value={current}
        onChange={(e) => {
          setCurrent(e.target.value);
          setInvalidPassword(false);
        }}
      />
      {invalidPassword && (
        <FieldError id="current-password-error">
          Your current password is incorrect. Try again.
        </FieldError>
      )}
    </Field>
  );
  return (
    <section className="owner-security">
      <MobilePanel variant="list" asChild>
        <Accordion
          type="single"
          collapsible
          disabled={busy}
          onValueChange={() => {
            setMessage("");
            setKey("");
            setCurrent("");
            setInvalidPassword(false);
          }}
        >
          <SecurityRow
            title="Change username"
            icon={UserRound}
            value={owner?.username}
          >
            <form
              onSubmit={(event) => {
                event.preventDefault();
                if (!owner || !username) return;
                void run(async () => {
                  await authRequest("owner", { username }, "PATCH");
                  setOwner({ ...owner, username });
                  setMessage("Username saved.");
                });
              }}
            >
              <label>
                New username
                <Input
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  maxLength={100}
                  value={username ?? owner?.username ?? ""}
                  onChange={(e) => setUsername(e.target.value)}
                />
              </label>
              {verification}
              <Button
                variant="primary"
                disabled={
                  busy || !owner || !username || username === owner.username
                }
              >
                Save username
              </Button>
              {feedback}
            </form>
          </SecurityRow>
          <SecurityRow title="Change password" icon={LockKeyhole}>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void run(async () => {
                  await authRequest("owner", { password }, "PATCH");
                  setPassword("");
                  broadcastLogout();
                });
              }}
            >
              {verification}
              <label>
                New password
                <Input
                  type="password"
                  autoComplete="new-password"
                  required
                  minLength={8}
                  maxLength={1024}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </label>
              <p id="logout-warning">
                Changing your password signs you out of all browsers.
              </p>
              <Button
                variant="primary"
                disabled={busy}
                aria-describedby="logout-warning"
              >
                Save new password
              </Button>
              {feedback}
            </form>
          </SecurityRow>
          <SecurityRow title="Manage API key" icon={KeyRound}>
            <p>
              Use this key to connect integrations and MCP clients to Crate
              Digger.
            </p>
            {owner?.legacy_key_ignored && (
              <p>
                The legacy environment or mounted key is ignored after
                migration. Remove that input from your deployment.
              </p>
            )}
            <form
              onSubmit={(event) => {
                event.preventDefault();
                accessKey("reveal");
              }}
            >
              {verification}
              {key && (
                <Input aria-label="Integration API key" readOnly value={key} />
              )}
              <div className="security-actions">
                {key ? (
                  <>
                    <Button
                      type="button"
                      variant="primary"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          await navigator.clipboard.writeText(key);
                          setMessage("Copied.");
                        })
                      }
                    >
                      Copy API key
                    </Button>
                    <Button
                      type="button"
                      disabled={busy}
                      onClick={() => setKey("")}
                    >
                      Hide API key
                    </Button>
                  </>
                ) : (
                  <Button variant="primary" disabled={busy}>
                    Reveal API key
                  </Button>
                )}
                <ConfirmAction
                  disabled={busy}
                  trigger="Regenerate API key"
                  title="Regenerate API key?"
                  description="The current key will stop working immediately. Update your API and MCP clients with the new key to reconnect."
                  action="Regenerate"
                  onConfirm={() => accessKey("rotate")}
                />
              </div>
              {feedback}
            </form>
          </SecurityRow>
          <SecurityRow title="Log out" icon={MonitorSmartphone}>
            <div className="security-actions">
              <Button
                disabled={busy}
                onClick={() => void run(() => logout(false), false)}
              >
                Log out this browser
              </Button>
              <ConfirmAction
                disabled={busy}
                trigger="Log out all browsers"
                title="Log out everywhere?"
                description="This will end every browser session, including this one."
                action="Log out everywhere"
                onConfirm={() => void run(() => logout(true), false)}
              />
            </div>
            {feedback}
          </SecurityRow>
        </Accordion>
      </MobilePanel>
      {!owner && feedback}
    </section>
  );
}

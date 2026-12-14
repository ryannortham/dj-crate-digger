import { MobilePanel } from "@/components/screen";
import { MobileRowContent } from "@/components/mobile-list-row";
import { useMobile } from "@/hooks/use-mobile";
import { useState, type ReactNode } from "react";
import {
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
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { authRequest, broadcastLogout } from "@/lib/auth";
import { ConfirmAction, useOwnerActions } from "./owner-actions";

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

export function Security() {
  const {
    owner,
    setOwner,
    busy,
    run,
    reset,
    setMessage,
    feedback,
    verification,
  } = useOwnerActions();
  const [username, setUsername] = useState<string>();
  const [password, setPassword] = useState("");
  async function logout(all: boolean) {
    await authRequest(all ? "logout-all" : "logout", {});
    broadcastLogout();
  }
  return (
    <section className="owner-security">
      <MobilePanel variant="list" asChild>
        <Accordion
          type="single"
          collapsible
          disabled={busy}
          onValueChange={reset}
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

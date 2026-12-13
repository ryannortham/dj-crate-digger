import { useMobile } from "@/hooks/use-mobile";
import { useEffect, useState } from "react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { authRequest, broadcastLogout, type AuthState } from "@/lib/auth";

export function Security() {
  const compact = useMobile();
  const [confirmAll, setConfirmAll] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [current, setCurrent] = useState("");
  const [verifiedUntil, setVerifiedUntil] = useState(0);
  const [key, setKey] = useState("");
  const [legacy, setLegacy] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    void authRequest<AuthState>("state").then((state) => {
      setUsername(state.username ?? "");
      setLegacy(!!state.legacy_key_ignored);
    });
  }, []);
  async function run(work: () => Promise<void>, verify = true) {
    setBusy(true);
    setMessage("");
    try {
      if (verify && Date.now() >= verifiedUntil) {
        await authRequest("verify", { password: current });
        setVerifiedUntil(Date.now() + 295_000);
        setCurrent("");
      }
      await work();
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function logout(all: boolean) {
    await authRequest(all ? "logout-all" : "logout", {});
    broadcastLogout();
  }
  return (
    <section className="owner-security mx-auto flex w-full max-w-xl flex-col gap-5 p-6">
      <h2 className="text-xl font-semibold">
        {compact ? "Account" : "Security"}
      </h2>
      <p>
        One owner account. Confirm your current password for account and API-key
        changes; verification lasts five minutes.
      </p>
      <label>
        Current password
        <Input
          type="password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
        />
      </label>
      <form
        className="flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            await authRequest("owner", { username }, "PATCH");
            setMessage("Username saved.");
          });
        }}
      >
        <label>
          Username
          <Input
            autoComplete="username"
            required
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <Button disabled={busy}>Save username</Button>
      </form>
      <form
        className="flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            await authRequest("owner", { password }, "PATCH");
            setPassword("");
            broadcastLogout();
          });
        }}
      >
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
        {compact && (
          <p id="logout-warning" className="text-sm text-muted-foreground">
            Changing your password signs you out of all browsers.
          </p>
        )}
        <Button
          disabled={busy}
          aria-describedby={compact ? "logout-warning" : undefined}
        >
          {compact
            ? "Change password"
            : "Change password and log out all browsers"}
        </Button>
      </form>
      <h3 className="font-semibold">Integration API key</h3>
      {legacy && (
        <p>
          The legacy environment or mounted key is ignored after migration.
          Remove that input from your deployment.
        </p>
      )}
      <p>Regenerating disconnects existing API and MCP clients immediately.</p>
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={busy}
          onClick={() =>
            void run(async () =>
              setKey(
                (await authRequest<{ key: string }>("key/reveal", {})).key,
              ),
            )
          }
        >
          Reveal API key
        </Button>
        <Button
          disabled={busy}
          onClick={() =>
            void run(async () =>
              setKey(
                (await authRequest<{ key: string }>("key/rotate", {})).key,
              ),
            )
          }
        >
          Regenerate API key
        </Button>
      </div>
      {key && (
        <div className="flex flex-col gap-2">
          <Input aria-label="Integration API key" readOnly value={key} />
          <Button
            onClick={() =>
              void run(async () => {
                await navigator.clipboard.writeText(key);
                setMessage("Copied.");
              })
            }
          >
            Copy API key
          </Button>
          <Button onClick={() => setKey("")}>Hide API key</Button>
        </div>
      )}
      {compact && <h3 className="font-semibold">Sessions</h3>}
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={busy}
          onClick={() => void run(() => logout(false), false)}
        >
          Log out{compact ? " this browser" : ""}
        </Button>
        {!confirmAll ? (
          <Button
            disabled={busy}
            variant="ghost"
            className="text-muted-foreground"
            onClick={() => setConfirmAll(true)}
          >
            Log out all browsers
          </Button>
        ) : (
          <div role="group" aria-label="Confirm logout" className="grid gap-3">
            <p>This will end every browser session, including this one.</p>
            <div className="flex flex-wrap gap-2">
              <Button
                disabled={busy}
                variant="outline"
                onClick={() => setConfirmAll(false)}
              >
                Cancel
              </Button>
              <Button
                disabled={busy}
                variant="destructive"
                onClick={() => void run(() => logout(true), false)}
              >
                Confirm log out everywhere
              </Button>
            </div>
          </div>
        )}
      </div>
      {message && <p role="status">{message}</p>}
    </section>
  );
}

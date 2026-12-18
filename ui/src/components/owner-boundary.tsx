import { MobilePanel } from "@/components/screen";
import { Eye, EyeOff } from "lucide-react";
import { PageWatermark, ScreenBrandMark } from "@/components/brand-mark";
import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type FormEvent,
} from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldLabel, FieldDescription } from "@/components/ui/field";
import {
  InputGroup,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import {
  authRequest,
  initialOwnerState,
  setAuth,
  expireAuth,
  type AuthState,
} from "@/lib/auth";
import { clearAudioCache } from "@/features/playback-cache";
import { queryClient } from "@/lib/api";
import { clearDrafts, suspendDrafts } from "@/lib/autosave";

function hideOwnerData() {
  suspendDrafts();
  void clearAudioCache().catch(() => undefined);
  document.querySelectorAll("audio").forEach((audio) => {
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
  });
  void queryClient.cancelQueries();
  queryClient.clear();
}

export function OwnerBoundary({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState | null>(null);
  const [error, setError] = useState("");
  const wasAuthenticated = useRef(false);
  const refreshNumber = useRef(0);
  const [busy, setBusy] = useState(false);
  async function refresh(initial?: Promise<AuthState>) {
    const number = ++refreshNumber.current;
    try {
      const next = await (initial ?? authRequest<AuthState>("state"));
      if (number !== refreshNumber.current) return;
      if (wasAuthenticated.current && !next.authenticated) {
        hideOwnerData();
      }
      wasAuthenticated.current = next.authenticated;
      setAuth(next);
      setState(next);
    } catch (e) {
      if (number === refreshNumber.current) setError((e as Error).message);
    }
  }
  useEffect(() => {
    void refresh(initialOwnerState());
    const stop = () => {
      hideOwnerData();
      setState((old) => (old ? { ...old, authenticated: false } : old));
      void refresh();
    };
    const logout = () => {
      clearDrafts();
      stop();
    };
    const storage = (event: StorageEvent) => {
      if (event.key === "crate-digger-logout") logout();
    };
    // A backgrounded tab can still show the login form after another tab signs in.
    const resume = () => {
      if (document.visibilityState === "visible") void refresh();
    };
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("owner-expired", stop);
    window.addEventListener("owner-logout", logout);
    window.addEventListener("storage", storage);
    // Detect revocation even while idle, with no library requests or active stream.
    const timer = setInterval(() => void refresh(), 20_000);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("owner-expired", stop);
      window.removeEventListener("owner-logout", logout);
      window.removeEventListener("storage", storage);
    };
  }, []);
  useEffect(() => {
    if (!state?.authenticated || !state.expires) return;
    const expires = state.expires * 1000;
    let timer: ReturnType<typeof setTimeout>;
    const check = () => {
      const remaining = expires - Date.now();
      if (remaining <= 0) expireAuth();
      else timer = setTimeout(check, Math.min(remaining, 86_400_000));
    };
    check();
    return () => clearTimeout(timer);
  }, [state?.authenticated, state?.expires]);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const data = new FormData(event.currentTarget);
    try {
      const next = await authRequest<AuthState>(
        state?.configured ? "login" : "setup",
        {
          username: data.get("username"),
          password: data.get("password"),
          code: data.get("code") ?? "",
          remember: data.get("remember") === "on",
        },
      );
      setAuth(next);
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (state?.authenticated) return children;
  if (!state && !error)
    return (
      <main className="owner-entry" data-page-loading="">
        <span role="status" className="sr-only">
          Connecting…
        </span>
        <PageWatermark />
      </main>
    );
  const feedback = error && (
    <Alert variant="destructive">
      <AlertDescription>{error}</AlertDescription>
    </Alert>
  );
  return (
    <main className="owner-entry flex flex-col items-center justify-center gap-7">
      <h1 className="flex items-center gap-3 text-2xl font-semibold">
        <ScreenBrandMark desktopClassName="size-9 text-primary" />
        Crate Digger
      </h1>
      <MobilePanel asChild variant="content">
        <Card className="w-full max-w-[25rem] gap-5 py-6 sm:py-8">
          <CardHeader className="sm:px-8">
            <h2>
              {!state
                ? "Connecting…"
                : state.configured
                  ? "Sign in"
                  : "Set up owner"}
            </h2>
          </CardHeader>
          <CardContent className="sm:px-8">
            {!state ? (
              <div className="grid gap-4">
                {feedback}
                {error && <Button onClick={() => void refresh()}>Retry</Button>}
              </div>
            ) : (
              <form
                onSubmit={(event) => void submit(event)}
                className="grid gap-5"
              >
                {!state.configured && (
                  <Field className="gap-2">
                    <FieldLabel htmlFor="owner-code">Setup code</FieldLabel>
                    <Input
                      id="owner-code"
                      className="h-11"
                      name="code"
                      required
                      autoComplete="one-time-code"
                      aria-describedby="owner-code-help"
                    />
                    <FieldDescription id="owner-code-help">
                      Run <code>crate-digger owner setup-code</code> in the
                      container, then enter its code here.
                    </FieldDescription>
                  </Field>
                )}
                <Field className="gap-2">
                  <FieldLabel htmlFor="owner-username">Username</FieldLabel>
                  <Input
                    id="owner-username"
                    className="h-11"
                    name="username"
                    required
                    autoComplete="username"
                    autoCapitalize="none"
                    spellCheck={false}
                    maxLength={100}
                  />
                </Field>
                <OwnerPassword configured={state.configured} />
                <Field orientation="horizontal" className="-my-2 gap-2.5">
                  <Checkbox
                    id="owner-remember"
                    name="remember"
                    className="size-5"
                  />
                  <FieldLabel
                    htmlFor="owner-remember"
                    className="min-h-11 cursor-pointer font-normal"
                  >
                    Stay signed in
                  </FieldLabel>
                </Field>
                {feedback}
                <Button
                  disabled={busy}
                  type="submit"
                  variant="primary"
                  className="h-12 text-base"
                >
                  {state.configured ? "Sign in" : "Create owner"}
                </Button>
              </form>
            )}
          </CardContent>
        </Card>
      </MobilePanel>
    </main>
  );
}

function OwnerPassword({ configured }: { configured: boolean }) {
  const [visible, setVisible] = useState(false);
  const Icon = visible ? EyeOff : Eye;
  return (
    <Field className="gap-2">
      <FieldLabel htmlFor="owner-password">Password</FieldLabel>
      <InputGroup className="h-11">
        <InputGroupInput
          id="owner-password"
          name="password"
          type={visible ? "text" : "password"}
          required
          minLength={configured ? undefined : 8}
          maxLength={1024}
          autoComplete={configured ? "current-password" : "new-password"}
          className="h-full"
        />
        <InputGroupButton
          size="icon-sm"
          className="size-11 text-muted-foreground hover:text-foreground"
          onPointerDown={(event) => event.preventDefault()}
          aria-label={visible ? "Hide password" : "Show password"}
          onClick={() => setVisible((previous) => !previous)}
        >
          <Icon className="size-5" aria-hidden />
        </InputGroupButton>
      </InputGroup>
    </Field>
  );
}

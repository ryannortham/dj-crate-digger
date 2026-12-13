import { Eye, EyeOff } from "lucide-react";
import { BrandMark } from "@/components/brand-mark";
import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type FormEvent,
} from "react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import {
  authRequest,
  initialOwnerState,
  setAuth,
  expireAuth,
  type AuthState,
} from "@/lib/auth";
import { queryClient } from "@/lib/api";
import { clearDrafts, suspendDrafts } from "@/lib/autosave";

function hideOwnerData() {
  suspendDrafts();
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
    window.addEventListener("owner-expired", stop);
    window.addEventListener("owner-logout", logout);
    window.addEventListener("storage", storage);
    // Detect revocation even while idle, with no library requests or active stream.
    const timer = setInterval(() => void refresh(), 20_000);
    return () => {
      clearInterval(timer);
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
  return (
    <main className="owner-entry mx-auto flex min-h-screen max-w-sm flex-col justify-center gap-4 p-6">
      <h1 className="flex items-center gap-2.5 text-2xl font-semibold">
        <BrandMark className="size-7 text-primary" />
        Crate Digger
      </h1>
      {!state ? (
        <>
          <p>Connecting…</p>
          {error && <p role="alert">{error}</p>}
          <Button onClick={() => void refresh()}>Retry</Button>
        </>
      ) : (
        <form
          onSubmit={(event) => void submit(event)}
          className="flex flex-col gap-4"
        >
          <h2>{state.configured ? "Sign in" : "Set up owner"}</h2>
          {!state.configured && (
            <>
              <p>
                Run <code>crate-digger owner setup-code</code> in the container,
                then enter its code here.
              </p>
              <label>
                Setup code
                <Input name="code" required autoComplete="one-time-code" />
              </label>
            </>
          )}
          <label>
            Username
            <Input
              className="h-11"
              name="username"
              required
              autoComplete="username"
              maxLength={100}
            />
          </label>
          <OwnerPassword configured={state.configured} />
          <label className="flex items-center gap-2">
            <input type="checkbox" name="remember" />
            Remember me for 30 days
          </label>
          {error && <p role="alert">{error}</p>}
          <Button disabled={busy} type="submit">
            {state.configured ? "Sign in" : "Create owner"}
          </Button>
        </form>
      )}
    </main>
  );
}

function OwnerPassword({ configured }: { configured: boolean }) {
  const [visible, setVisible] = useState(false);
  return (
    <div>
      <label htmlFor="owner-password">Password</label>
      <div className="relative">
        <Input
          id="owner-password"
          name="password"
          type={visible ? "text" : "password"}
          required
          minLength={configured ? undefined : 8}
          maxLength={1024}
          autoComplete={configured ? "current-password" : "new-password"}
          className="h-11 pr-12"
        />
        <Button
          type="button"
          variant="ghost"
          size="icon"
          tooltip={false}
          className="absolute inset-y-0 right-0 size-11 text-muted-foreground hover:text-foreground"
          onPointerDown={(event) => event.preventDefault()}
          aria-label={visible ? "Hide password" : "Show password"}
          onClick={() => setVisible((previous) => !previous)}
        >
          {visible ? (
            <EyeOff className="size-5" aria-hidden />
          ) : (
            <Eye className="size-5" aria-hidden />
          )}
        </Button>
      </div>
    </div>
  );
}

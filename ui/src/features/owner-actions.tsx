import { useEffect, useEffectEvent, useState } from "react";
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
import { authRequest, type AuthState } from "@/lib/auth";

export function ConfirmAction({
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

export function useOwnerActions({
  passwordLabel = "Current password",
  onLock,
}: {
  passwordLabel?: string;
  onLock?: () => void;
} = {}) {
  const [owner, setOwner] = useState<AuthState>();
  const [current, setCurrent] = useState("");
  const [invalidPassword, setInvalidPassword] = useState(false);
  const [verifiedUntil, setVerifiedUntil] = useState(0);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    void authRequest<AuthState>("state")
      .then(setOwner)
      .catch((error: Error) => setMessage(error.message));
  }, []);
  const expire = useEffectEvent(() => {
    setVerifiedUntil(0);
    onLock?.();
  });
  useEffect(() => {
    if (!verifiedUntil) return;
    const timer = setTimeout(() => expire(), verifiedUntil - Date.now());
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
        onLock?.();
      }
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const feedback = message && <p role="status">{message}</p>;
  const verification = !verifiedUntil && (
    <Field className="gap-1.5" data-invalid={invalidPassword}>
      <FieldLabel htmlFor="current-password">{passwordLabel}</FieldLabel>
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
  function reset() {
    setCurrent("");
    setMessage("");
    setInvalidPassword(false);
  }
  return {
    owner,
    setOwner,
    busy,
    run,
    reset,
    setMessage,
    feedback,
    verification,
  };
}

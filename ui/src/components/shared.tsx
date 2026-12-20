import { useErrorToast } from "./error-toast";
import type { ReactNode } from "react";
import { LoaderCircle } from "lucide-react";
import { Hint } from "@/components/ui/tooltip";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { safeUrl } from "@/lib/format";

export function Choice({
  label,
  value,
  options,
  onChange,
  disabled,
  id,
  help,
  ...triggerProps
}: {
  label: string;
  value: string;
  options: readonly (readonly [string, string])[];
  onChange: (value: string) => void;
  disabled?: boolean;
  id?: string;
  help?: string;
} & Pick<
  React.ComponentProps<typeof SelectTrigger>,
  "aria-describedby" | "aria-invalid"
>) {
  return (
    <Select
      value={value || "__none"}
      onValueChange={(v) => onChange(v === "__none" ? "" : v)}
      disabled={disabled}
    >
      <Hint content={help}>
        <SelectTrigger
          {...triggerProps}
          className="w-full"
          id={id}
          aria-label={label}
        >
          <SelectValue />
        </SelectTrigger>
      </Hint>
      <SelectContent>
        {options.map(([key, text]) => (
          <SelectItem key={key} value={key || "__none"}>
            {text}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
export function Loading({
  text = "Loading…",
  children,
  className,
}: {
  text?: string;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={className ?? (children ? undefined : "py-6")}
      role="status"
      aria-label={text}
    >
      {children ? (
        <>
          <span className="sr-only">{text}</span>
          <div aria-hidden="true">{children}</div>
        </>
      ) : (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <LoaderCircle
            className="size-4 motion-safe:animate-spin"
            aria-hidden="true"
          />
          {text}
        </p>
      )}
    </div>
  );
}
/** One status for a list whose final length is unknown. */
export function ListLoading({
  label,
  inline = false,
  visible = false,
}: {
  label: string;
  inline?: boolean;
  visible?: boolean;
}) {
  return (
    <div
      role="status"
      aria-label={label}
      data-list-loading=""
      className={`flex shrink-0 items-center justify-center text-muted-foreground ${inline ? "size-9" : "h-11 w-full"}`}
    >
      <LoaderCircle
        className="size-4 motion-safe:animate-spin"
        aria-hidden="true"
      />
      <span className={visible ? "ml-2 text-sm" : "sr-only"}>{label}</span>
    </div>
  );
}

export function Failure({
  error,
  retry,
}: {
  error: Error | string;
  retry?: () => void;
}) {
  useErrorToast(error, { retry, retryLabel: "Reload" });
  return null;
}

export function ExternalLink({
  href,
  children,
  className,
  title,
  ...props
}: React.ComponentProps<"a">) {
  const url = safeUrl(href);
  return url ? (
    <Hint content={title}>
      <a
        {...props}
        href={url}
        className={className}
        target="_blank"
        rel="noopener noreferrer"
      >
        {children}
      </a>
    </Hint>
  ) : (
    <span className={className}>{children}</span>
  );
}
export function SaveFeedback({
  saving,
  error,
  retry,
  label,
}: {
  saving: boolean;
  error: string;
  retry: () => void;
  label?: string;
}) {
  useErrorToast(error, {
    title: "Couldn’t save",
    retry,
    retryLabel: "Retry",
    retryAriaLabel: label,
  });
  return (
    <div role="status" aria-live="polite" className="save-status text-sm">
      {saving && <span className="text-muted-foreground">Saving…</span>}
    </div>
  );
}

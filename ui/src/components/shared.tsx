import type { ReactNode } from "react";
import { LoaderCircle } from "lucide-react";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import {
  Field as FieldRoot,
  FieldLabel,
  FieldDescription,
} from "@/components/ui/field";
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
export function Field({
  id,
  label,
  help,
  children,
}: {
  id: string;
  label: string;
  help?: string;
  children: ReactNode;
}) {
  return (
    <FieldRoot className="gap-2">
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      {help && <FieldDescription id={`${id}-help`}>{help}</FieldDescription>}
      {children}
    </FieldRoot>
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
export function Failure({
  error,
  retry,
}: {
  error: Error | string;
  retry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="space-y-3 rounded-lg border border-destructive/30 bg-destructive/5 p-4"
    >
      <p>{typeof error === "string" ? error : error.message}</p>
      {retry && (
        <Button variant="outline" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  );
}
export function ExternalLink({
  href,
  children,
  className,
  ...props
}: React.ComponentProps<"a">) {
  const url = safeUrl(href);
  return url ? (
    <a
      {...props}
      href={url}
      className={className}
      target="_blank"
      rel="noopener noreferrer"
    >
      {children}
    </a>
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
  return (
    <div role="status" aria-live="polite" className="save-status text-sm">
      {saving && <span className="text-muted-foreground">Saving…</span>}
      {error && (
        <div className="flex flex-wrap items-center gap-2 text-destructive">
          <span>Couldn’t save. {error}</span>
          <Button
            variant="outline"
            size="sm"
            aria-label={label}
            onClick={retry}
          >
            Retry
          </Button>
        </div>
      )}
    </div>
  );
}

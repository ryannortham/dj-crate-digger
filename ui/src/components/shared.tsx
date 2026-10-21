import type { ReactNode } from "react";
import { LoaderCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { safeUrl } from "@/lib/format";

export function Choice({
  label,
  value,
  options,
  onChange,
  disabled,
  id,
  title,
}: {
  label: string;
  value: string;
  options: readonly (readonly [string, string])[];
  onChange: (value: string) => void;
  disabled?: boolean;
  id?: string;
  title?: string;
}) {
  return (
    <Select
      value={value || "__none"}
      onValueChange={(v) => onChange(v === "__none" ? "" : v)}
      disabled={disabled}
    >
      <SelectTrigger
        className="w-full"
        id={id}
        aria-label={label}
        title={title}
      >
        <SelectValue />
      </SelectTrigger>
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
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      {help && (
        <p id={`${id}-help`} className="text-sm text-muted-foreground">
          {help}
        </p>
      )}
      {children}
    </div>
  );
}
export function Loading({ text = "Loading…" }: { text?: string }) {
  return (
    <div className="space-y-4 py-6" role="status">
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <LoaderCircle className="size-4 animate-spin" />
        {text}
      </p>
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-16 w-4/5" />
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

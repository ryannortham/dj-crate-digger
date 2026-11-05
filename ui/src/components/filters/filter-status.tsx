import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { CommandEmpty, CommandGroup } from "@/components/ui/command";

export function FilterStatus({
  loading,
  error,
  retry,
  notice,
  empty,
  loadingMessage = "Loading filters…",
  emptyMessage = "No matching filters.",
}: {
  loading: boolean;
  error: boolean;
  retry?: () => void;
  notice?: ReactNode;
  empty: boolean;
  loadingMessage?: string;
  emptyMessage?: string;
}) {
  return (
    <>
      {notice && (
        <p className="px-3 py-2 text-xs text-muted-foreground">{notice}</p>
      )}
      {(loading || error) && (
        <CommandGroup>
          {loading && (
            <p
              role="status"
              className="px-3 py-2 text-sm text-muted-foreground"
            >
              {loadingMessage}
            </p>
          )}
          {error && (
            <div className="px-3 py-2 text-sm">
              Couldn’t load filter options.{" "}
              {retry && (
                <Button
                  type="button"
                  variant="link"
                  size="sm"
                  onKeyDown={(event) => event.stopPropagation()}
                  onClick={retry}
                >
                  Retry
                </Button>
              )}
            </div>
          )}
        </CommandGroup>
      )}
      {!loading && !error && empty && (
        <CommandEmpty>{emptyMessage}</CommandEmpty>
      )}
    </>
  );
}

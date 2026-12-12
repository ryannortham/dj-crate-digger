import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { BrandMark } from "@/components/brand-mark";

export function EmptyState({
  compact = false,
  title,
  children,
}: {
  compact?: boolean;
  title?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state" data-compact={compact || undefined}>
      <BrandMark className="empty-state-mark" />
      {title && <h2>{title}</h2>}
      {children}
    </div>
  );
}

export function RetryState({ retry }: { retry: () => void }) {
  return (
    <EmptyState>
      <Button variant="outline" onClick={retry}>
        Retry
      </Button>
    </EmptyState>
  );
}

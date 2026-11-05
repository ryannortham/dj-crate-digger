import type { ReactNode } from "react";
import { AudioLines } from "lucide-react";

export function EmptyState({
  title,
  children,
}: {
  title?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <AudioLines className="empty-state-mark" aria-hidden="true" />
      {title && <h2>{title}</h2>}
      {children}
    </div>
  );
}

import { createContext, useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

const HeaderTarget = createContext<HTMLDivElement | null>(null);

export function WorkspacePanel({
  children,
  topbar,
}: {
  children: ReactNode;
  topbar?: ReactNode;
}) {
  const [header, setHeader] = useState<HTMLDivElement | null>(null);
  return (
    <HeaderTarget value={header}>
      <div className="main-panel">
        {topbar}
        <div
          ref={setHeader}
          className="workspace-header group/tabs"
          data-orientation="horizontal"
        />
        {children}
      </div>
    </HeaderTarget>
  );
}

export function WorkspaceHeader({ children }: { children: ReactNode }) {
  const target = useContext(HeaderTarget);
  return target ? createPortal(children, target) : null;
}

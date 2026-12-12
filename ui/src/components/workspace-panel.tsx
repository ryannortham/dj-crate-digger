import { createContext, useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

const HeaderTarget = createContext<HTMLDivElement | null>(null);

const SettingsEntry = createContext<ReactNode>(null);

export function MobileSettingsButton() {
  return useContext(SettingsEntry);
}

export function WorkspacePanel({
  children,
  settingsEntry,
}: {
  children: ReactNode;
  settingsEntry?: ReactNode;
}) {
  const [header, setHeader] = useState<HTMLDivElement | null>(null);
  return (
    <HeaderTarget value={header}>
      <SettingsEntry value={settingsEntry}>
        <div className="main-panel">
          <div
            ref={setHeader}
            className="workspace-header group/tabs"
            data-orientation="horizontal"
          />
          {children}
        </div>
      </SettingsEntry>
    </HeaderTarget>
  );
}

export function WorkspaceHeader({ children }: { children: ReactNode }) {
  const target = useContext(HeaderTarget);
  return target ? createPortal(children, target) : null;
}

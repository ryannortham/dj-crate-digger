import { createContext, useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import type { Track } from "@/lib/types";
type OpenTrack = (track: Track, items: Track[]) => void;
const TrackDetails = createContext<OpenTrack | undefined>(undefined);
export const useOpenTrack = () => useContext(TrackDetails);

const HeaderTarget = createContext<HTMLDivElement | null>(null);

const SettingsEntry = createContext<ReactNode>(null);

export function MobileSettingsButton() {
  return useContext(SettingsEntry);
}

export function WorkspacePanel({
  children,
  settingsEntry,
  openTrack,
}: {
  children: ReactNode;
  settingsEntry?: ReactNode;
  openTrack?: OpenTrack;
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
          <TrackDetails value={openTrack}>{children}</TrackDetails>
        </div>
      </SettingsEntry>
    </HeaderTarget>
  );
}

export function WorkspaceHeader({ children }: { children: ReactNode }) {
  const target = useContext(HeaderTarget);
  return target ? createPortal(children, target) : null;
}

import { createContext, useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { PageWatermark, ScreenBrandMark } from "@/components/brand-mark";

import type { Track } from "@/lib/types";
type OpenTrack = (track: Track, items: Track[]) => void;
const TrackDetails = createContext<OpenTrack | undefined>(undefined);
export const useOpenTrack = () => useContext(TrackDetails);

const HeaderTarget = createContext<HTMLDivElement | null>(null);

export function WorkspacePanel({
  children,
  openTrack,
}: {
  children: ReactNode;
  openTrack?: OpenTrack;
}) {
  const [header, setHeader] = useState<HTMLDivElement | null>(null);
  return (
    <HeaderTarget value={header}>
      <div className="main-panel">
        <div
          ref={setHeader}
          className="workspace-header group/tabs"
          data-orientation="horizontal"
        >
          <ScreenBrandMark />
        </div>
        <TrackDetails value={openTrack}>{children}</TrackDetails>
        <PageWatermark />
      </div>
    </HeaderTarget>
  );
}

export function WorkspaceHeader({ children }: { children: ReactNode }) {
  const target = useContext(HeaderTarget);
  return target ? createPortal(children, target) : null;
}

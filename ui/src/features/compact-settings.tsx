import { type ReactNode } from "react";
import {
  Activity,
  ChevronLeft,
  ChevronRight,
  LockKeyhole,
  Plug,
  Settings,
  SlidersHorizontal,
  Tags,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import type { View } from "@/lib/types";
import { pageState } from "@/hooks/use-phone-navigation";
import { useMedia } from "@/hooks/use-media";

const icons = {
  discovery: SlidersHorizontal,
  connections: Plug,
  grouping: Tags,
  security: LockKeyhole,
  activity: Activity,
};

function iconFor(view: View) {
  return icons[view as keyof typeof icons] ?? Settings;
}

type Options = readonly (readonly [View, string])[];
export function SettingsIndex({
  navigate,
  options,
}: {
  navigate: (target: View) => void;
  options: Options;
}) {
  return (
    <nav
      aria-label="Settings sections"
      className="settings-index flex flex-col divide-y"
    >
      {options.map(([target, label]) => {
        const Icon = iconFor(target);
        return (
          <Button
            variant="ghost"
            className="h-14 justify-start gap-3 text-base"
            key={target}
            onClick={() => navigate(target)}
          >
            <Icon className="size-5 text-primary" />
            {label}
            <ChevronRight className="ml-auto text-muted-foreground" />
          </Button>
        );
      })}
    </nav>
  );
}
export function CompactSettings({
  view,
  navigate,
  options,
}: {
  view: View;
  navigate: (target: View) => void;
  options: Options;
}) {
  const index = view === "settings";
  if (!index && !options.some(([target]) => target === view))
    return (
      <Button
        variant="ghost"
        size="icon"
        id="mobile-settings"
        className="size-11"
        aria-label="Settings"
        onClick={() => navigate("settings")}
      >
        <Settings className="size-5" />
      </Button>
    );
  return (
    <Button
      variant="ghost"
      size="icon"
      className="size-11 -ml-2"
      aria-label={index ? "Back" : "Back to settings"}
      onClick={() => {
        const from = pageState()?.from;
        if (index ? from : from === "settings") history.back();
        else navigate(index ? "queue" : "settings");
      }}
    >
      <ChevronLeft />
    </Button>
  );
}

export function CompactShortcuts({ children }: { children: ReactNode }) {
  return useMedia("(max-width: 600px)") ? (
    <details className="compact-shortcuts">
      <summary className="cursor-pointer py-3 font-semibold">
        Keyboard shortcuts
      </summary>
      {children}
    </details>
  ) : (
    children
  );
}

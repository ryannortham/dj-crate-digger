import { MobilePanel } from "@/components/screen";
import {
  ChevronLeft,
  Logs,
  Palette,
  Plug,
  Settings,
  SlidersHorizontal,
  Tags,
  UserRound,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { MobileListRow } from "@/components/mobile-list-row";
import type { View } from "@/lib/types";
import { backPage, pageState } from "@/hooks/use-phone-navigation";

const icons = {
  security: UserRound,
  appearance: Palette,
  discovery: SlidersHorizontal,
  connections: Plug,
  grouping: Tags,
  activity: Logs,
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
    <MobilePanel variant="list" asChild>
      <nav aria-label="Settings sections" className="settings-index">
        {options.map(([target, label]) => {
          const Icon = iconFor(target);
          return (
            <MobileListRow
              variant="icon"
              leading={<Icon className="text-primary" />}
              key={target}
              onClick={() => navigate(target)}
            >
              {label}
            </MobileListRow>
          );
        })}
      </nav>
    </MobilePanel>
  );
}
export function CompactSettings({
  view,
  navigate,
}: {
  view: View;
  navigate: (target: View) => void;
}) {
  const index = view === "settings";
  return (
    <Button
      variant="ghost"
      size="icon"
      className="size-11 -ml-2"
      aria-label={index ? "Back" : "Back to settings"}
      onClick={() => {
        if (index && pageState()?.from) backPage();
        else navigate(index ? "queue" : "settings");
      }}
    >
      <ChevronLeft />
    </Button>
  );
}

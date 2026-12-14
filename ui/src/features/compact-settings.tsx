import { MobilePanel } from "@/components/screen";
import { type ReactNode } from "react";
import {
  ChevronDown,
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
import { MobileListRow, MobileRowContent } from "@/components/mobile-list-row";
import type { View } from "@/lib/types";
import { pageState } from "@/hooks/use-phone-navigation";
import { useMobile } from "@/hooks/use-mobile";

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
        if (index && pageState()?.from) history.back();
        else navigate(index ? "queue" : "settings");
      }}
    >
      <ChevronLeft />
    </Button>
  );
}

/** Show desktop sections inline while keeping their controls mounted on phones. */
export function SettingsDisclosure({
  title,
  detail,
  className,
  children,
}: {
  title: string;
  detail?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  if (!useMobile()) return children;
  return (
    <MobilePanel variant="list">
      <details className={className}>
        <summary className="settings-disclosure" data-mobile-trigger>
          <MobileRowContent trailing={detail}>{title}</MobileRowContent>
          <ChevronDown
            className="size-4 text-muted-foreground"
            aria-hidden="true"
          />
        </summary>
        {children}
      </details>
    </MobilePanel>
  );
}

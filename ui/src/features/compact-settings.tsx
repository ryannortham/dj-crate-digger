import { type ReactNode } from "react";
import {
  Activity,
  ChevronDown,
  ChevronLeft,
  LockKeyhole,
  Plug,
  Settings,
  SlidersHorizontal,
  Tags,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { MobileListRow } from "@/components/mobile-list-row";
import type { View } from "@/lib/types";
import { pageState } from "@/hooks/use-phone-navigation";
import { useMobile } from "@/hooks/use-mobile";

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
    <details className={className}>
      <summary className="settings-disclosure">
        <span className="flex-1">{title}</span>
        {detail}
        <ChevronDown
          className="size-4 text-muted-foreground"
          aria-hidden="true"
        />
      </summary>
      {children}
    </details>
  );
}

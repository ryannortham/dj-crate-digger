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
import {
  Sheet,
  SheetTrigger,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetClose,
} from "@/components/ui/sheet";
import type { View } from "@/lib/types";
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

export function CompactTabLabel({
  target,
  label,
}: {
  target: View;
  label: string;
}) {
  const Icon = iconFor(target);
  return (
    <>
      <Icon className="settings-tab-icon size-5" aria-hidden />
      <span className="settings-tab-label">{label}</span>
    </>
  );
}

export function CompactSettings({
  view,
  navigate,
  options,
}: {
  view: View;
  navigate: (target: View) => void;
  options: readonly (readonly [View, string])[];
}) {
  const compact = useMedia("(max-width: 600px)");
  if (!options.some(([target]) => target === view)) {
    return (
      <Button
        variant="ghost"
        size="icon"
        id="mobile-settings"
        className="size-11"
        aria-label="Settings"
        onClick={() => navigate("discovery")}
      >
        <Settings className="size-5" />
      </Button>
    );
  }
  if (!compact) return null;
  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button
          variant="ghost"
          aria-label="Back to settings"
          className="h-11 -ml-3 gap-1 text-muted-foreground"
        >
          <ChevronLeft /> Settings
        </Button>
      </SheetTrigger>
      <SheetContent
        side="bottom"
        className="settings-index max-h-[90dvh] gap-0 overflow-y-auto rounded-t-xl"
        aria-describedby={undefined}
      >
        <SheetHeader>
          <SheetTitle>Settings</SheetTitle>
        </SheetHeader>
        <nav
          aria-label="Settings sections"
          className="flex flex-col gap-1 px-3"
        >
          {options.map(([target, label]) => {
            const Icon = iconFor(target);
            return (
              <SheetClose key={target} asChild>
                <Button
                  variant="ghost"
                  className="h-12 justify-start gap-3 aria-current:bg-secondary"
                  aria-current={target === view ? "page" : undefined}
                  onClick={() => navigate(target)}
                >
                  <Icon className="size-5 text-primary" />
                  {label}
                  <ChevronRight className="ml-auto text-muted-foreground" />
                </Button>
              </SheetClose>
            );
          })}
        </nav>
      </SheetContent>
    </Sheet>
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

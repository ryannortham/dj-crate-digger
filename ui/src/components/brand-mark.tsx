import { createContext, useContext } from "react";
import favicon from "@/assets/favicon.svg?no-inline";
import { Button } from "@/components/ui/button";
import { useMobile } from "@/hooks/use-mobile";

export const SettingsNavigation = createContext<{
  open: () => void;
  active: boolean;
} | null>(null);

/** Only the signed-in phone workspace and its sheets can open Settings. */
export function ScreenBrandMark({
  desktopClassName,
}: {
  desktopClassName?: string;
}) {
  const settings = useContext(SettingsNavigation);
  if (!useMobile())
    return desktopClassName ? <BrandMark className={desktopClassName} /> : null;
  const mark = (
    <BrandMark className="brand-logo mobile-brand-mark text-primary" />
  );
  if (!settings) return mark;
  return (
    <Button
      type="button"
      size="icon"
      variant="ghost"
      tooltip={false}
      className="mobile-settings-trigger"
      data-view="settings"
      aria-label="Settings"
      aria-current={settings.active ? "page" : undefined}
      onClick={settings.open}
    >
      {mark}
    </Button>
  );
}

export function PageWatermark() {
  return (
    <div className="page-watermark" aria-hidden="true">
      <BrandMark centered className="size-full text-primary" />
    </div>
  );
}

export function BrandMark({
  className,
  centered = false,
}: {
  className: string;
  centered?: boolean;
}) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      viewBox={
        centered
          ? "-0.806142 0.386246 21.333333 21.333333"
          : "0 0 20.913438 20.913438"
      }
    >
      <use href={`${favicon}#mark`} />
    </svg>
  );
}

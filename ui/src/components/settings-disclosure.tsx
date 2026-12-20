import { useState, type ComponentProps, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { useMobile } from "@/hooks/use-mobile";
import { MobilePanel } from "@/components/screen";
import { MobileRowContent } from "@/components/mobile-list-row";
import { AccordionTrigger } from "@/components/ui/accordion";
import { CollapsibleTrigger } from "@/components/ui/collapsible";
import { Button } from "@/components/ui/button";
import { TraceCollapsibleTrigger, TraceLine } from "@/components/ui/trace";

type SettingsTriggerProps = ComponentProps<typeof MobileRowContent> &
  Pick<ComponentProps<"button">, "aria-label" | "aria-describedby"> &
  (
    | { variant: "accordion" | "collapsible" }
    | { variant: "summary"; hidden: boolean }
    | {
        variant: "trace";
        status?: ComponentProps<typeof TraceLine>["status"];
        selection?: { selected: boolean; choose: () => void; controls: string };
      }
    | {
        variant: "button";
        open: boolean;
        controls: string;
        onToggle: () => void;
      }
  );

/** The host owns focus, keyboard handling and open state. Every row uses the same label and status layout. */
export function SettingsTrigger(props: SettingsTriggerProps) {
  const { leading, children, subtitle, trailing } = props;
  const trigger = {
    className: "settings-trigger",
    "data-mobile-trigger": true,
    "aria-label": props["aria-label"],
    "aria-describedby": props["aria-describedby"],
  };
  const row = (
    <MobileRowContent leading={leading} subtitle={subtitle} trailing={trailing}>
      {children}
    </MobileRowContent>
  );
  const chevron = (
    <ChevronDown aria-hidden="true" className="size-4 text-muted-foreground" />
  );
  switch (props.variant) {
    case "accordion":
      return <AccordionTrigger {...trigger}>{row}</AccordionTrigger>;
    case "collapsible":
      return (
        <CollapsibleTrigger {...trigger}>
          {row}
          {chevron}
        </CollapsibleTrigger>
      );
    case "summary":
      return (
        <summary {...trigger} hidden={props.hidden}>
          {row}
          {chevron}
        </summary>
      );
    case "button":
      return (
        <Button
          {...trigger}
          type="button"
          variant="ghost"
          aria-controls={props.controls}
          aria-expanded={props.open}
          onClick={props.onToggle}
        >
          {row}
          {chevron}
        </Button>
      );
    case "trace":
      if (props.selection)
        return (
          <Button
            {...trigger}
            type="button"
            variant="ghost"
            aria-controls={props.selection.controls}
            aria-pressed={props.selection.selected}
            onClick={props.selection.choose}
          >
            <TraceLine status={props.status}>{row}</TraceLine>
          </Button>
        );
      return (
        <TraceCollapsibleTrigger {...trigger}>
          <TraceLine status={props.status}>{row}</TraceLine>
        </TraceCollapsibleTrigger>
      );
  }
}

/** Desktop fields stay inline. Remember the phone choice separately, including while setup loads. */
export function useSettingsDisclosure(defaultOpen = false) {
  const compact = useMobile();
  const [expanded, setExpanded] = useState<boolean>();
  return { compact, open: !compact || (expanded ?? defaultOpen), setExpanded };
}

export function SettingsDisclosure({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  const { compact, open, setExpanded } = useSettingsDisclosure();
  return (
    <MobilePanel variant="list">
      <details
        open={open}
        onToggle={(event) => {
          if (compact) setExpanded(event.currentTarget.open);
        }}
      >
        <SettingsTrigger variant="summary" hidden={!compact}>
          {title}
        </SettingsTrigger>
        {children}
      </details>
    </MobilePanel>
  );
}

import { useMobile } from "@/hooks/use-mobile";
import { ScreenBrandMark } from "@/components/brand-mark";
import { useRef, useState, type ComponentProps, type ReactNode } from "react";
import {
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { usePhoneLayer } from "@/hooks/use-phone-navigation";
import { Search } from "lucide-react";
import { InputGroup, InputGroupAddon } from "@/components/ui/input-group";
import { SheetContent, SheetTitle } from "@/components/ui/sheet";
import { TabsList } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import { Slot } from "radix-ui";
import "./mobile-panel.css";

/** Apply a phone surface without replacing a list, nav or form's semantics. */
export function MobilePanel({
  variant = "content",
  asChild,
  ...props
}: ComponentProps<"div"> & {
  variant?: "content" | "list" | "stack";
  asChild?: boolean;
}) {
  const Root = asChild ? Slot.Root : "div";
  return <Root data-mobile-panel={variant} {...props} />;
}

export function ScreenHeading({
  children,
  leading,
}: {
  children: ReactNode;
  leading?: ReactNode;
}) {
  return (
    <div className="page-heading">
      {leading}
      <h1 id="heading">{children}</h1>
    </div>
  );
}

// Screen navigation shares one presentation. Each screen keeps its own Radix
// triggers so that prefetch, keyboard handling and selection stay local.
export function ScreenTabs({
  children,
  ...props
}: {
  "aria-label": string;
  id?: string;
  children: ReactNode;
}) {
  return (
    <TabsList
      {...props}
      segmented
      className="screen-tabs"
      onPointerDownCapture={(event) => {
        // Radix can move focus programmatically after a touch, which some
        // browsers report as keyboard focus. Keep real keyboard focus visible.
        event.currentTarget.toggleAttribute(
          "data-touch",
          event.pointerType === "touch",
        );
      }}
      onKeyDownCapture={(event) =>
        event.currentTarget.removeAttribute("data-touch")
      }
      onBlurCapture={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget))
          event.currentTarget.removeAttribute("data-touch");
      }}
    >
      {children}
    </TabsList>
  );
}

// Keep cmdk and regular text inputs in control of their value and keyboard behaviour.
export function SearchField({ children, className }: ComponentProps<"div">) {
  const mobile = useMobile();
  return (
    <InputGroup className={cn("search-field", className)}>
      {mobile && (
        <InputGroupAddon>
          <Search aria-hidden="true" />
        </InputGroupAddon>
      )}
      {children}
    </InputGroup>
  );
}

// Selection is a destination. Focus the heading so the keyboard stays out of
// the way until the user actually chooses to search.
export function SelectionScreen({
  title,
  children,
  className,
  ...props
}: ComponentProps<typeof SheetContent> & { title: string }) {
  return (
    <SheetContent
      mobileHeader
      side="bottom"
      aria-describedby={undefined}
      className={cn("selection-screen h-dvh gap-0", className)}
      onOpenAutoFocus={(event) => {
        event.preventDefault();
        (event.currentTarget as HTMLElement)
          .querySelector<HTMLElement>("[data-slot=sheet-title]")
          ?.focus();
      }}
      onEscapeKeyDown={(event) => {
        if (event.isComposing) event.preventDefault();
      }}
      {...props}
    >
      <SheetTitle tabIndex={-1}>{title}</SheetTitle>
      <ScreenBrandMark />
      {children}
    </SheetContent>
  );
}

// Keep the same Radix dialog root and trigger at every width. Only the phone
// presentation adds a browser history entry.
export function useScreenDialog(id: string) {
  const mobile = useMobile();
  const [local, setLocal] = useState(false);
  const [active, setActive] = usePhoneLayer("dialog");
  const open = mobile ? active === id : local;
  function setOpen(next: boolean) {
    if (mobile) setActive(next ? id : undefined);
    else setLocal(next);
  }
  return [open, setOpen] as const;
}

export function ScreenDialogContent({
  title,
  children,
  className,
  onCloseAutoFocus,
}: {
  title: string;
  children: ReactNode;
  className?: string;
  onCloseAutoFocus?: ComponentProps<typeof DialogContent>["onCloseAutoFocus"];
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  if (useMobile())
    return (
      <SelectionScreen
        title={title}
        className="screen-dialog"
        onCloseAutoFocus={onCloseAutoFocus}
      >
        {children}
      </SelectionScreen>
    );
  return (
    <DialogContent
      className={className}
      aria-describedby={undefined}
      onCloseAutoFocus={onCloseAutoFocus}
      onOpenAutoFocus={(event) => {
        event.preventDefault();
        heading.current?.focus();
      }}
    >
      <DialogHeader>
        <DialogTitle ref={heading} tabIndex={-1} className="outline-none">
          {title}
        </DialogTitle>
      </DialogHeader>
      {children}
    </DialogContent>
  );
}

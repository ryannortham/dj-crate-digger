import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Drawer } from "@base-ui/react/drawer";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useSidebarOverlayStyle } from "@/hooks/use-sidebar-overlay-style";

const activeHandle = '[aria-roledescription="sortable"][aria-pressed="true"]';

// In the wide workspace the footer remains usable while the drawer is open.
export function SidebarDrawer({
  title,
  slot,
  icon,
  description,
  action,
  children,
}: {
  title: string;
  slot: string;
  icon: ReactNode;
  description: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  const sidebarStyle = useSidebarOverlayStyle();
  const [open, setOpen] = useState(false);
  const [bottom, setBottom] = useState(0);
  const popup = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const player = trigger.current?.closest("footer");
    if (!player) return;
    const measure = () =>
      setBottom(window.innerHeight - player.getBoundingClientRect().top);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(player);
    window.addEventListener("resize", measure);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [open]);
  return (
    <Drawer.Root
      open={open}
      onOpenChange={(next, details) => {
        if (
          details.reason === "escape-key" &&
          popup.current?.querySelector(activeHandle)
        ) {
          details.cancel();
          details.allowPropagation();
          return;
        }
        setOpen(next);
      }}
      swipeDirection="right"
      modal="trap-focus"
    >
      <Drawer.Trigger
        render={
          <Button
            ref={trigger}
            data-sidebar-trigger={slot}
            variant="ghost"
            size="icon"
            className="rounded-full"
            tooltip={title}
            aria-label={title}
          />
        }
      >
        {icon}
      </Drawer.Trigger>
      <Drawer.Portal>
        <Drawer.Backdrop
          className={`sidebar-drawer-backdrop ${slot}-backdrop`}
          style={{ bottom }}
        />
        <Drawer.Viewport
          className="sidebar-drawer-viewport"
          style={{
            ...sidebarStyle,
            bottom: sidebarStyle?.width ? sidebarStyle.bottom : bottom,
          }}
        >
          <Drawer.Popup
            ref={popup}
            data-slot={slot}
            className="sidebar-drawer"
            onKeyDown={(event) => {
              // Let the active sortable handle receive arrows and Escape at document level.
              if ((event.target as Element).closest(activeHandle))
                event.preventBaseUIHandler();
            }}
            initialFocus={() => popup.current}
            finalFocus={trigger}
          >
            <div className="flex items-center justify-between px-5 py-4">
              <Drawer.Title className="flex-1 text-lg font-semibold">
                {title}
              </Drawer.Title>
              {action}
              <Drawer.Close
                render={
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Close ${title.toLowerCase()}`}
                  />
                }
              >
                <X />
              </Drawer.Close>
            </div>
            <Drawer.Description className="sr-only">
              {description}
            </Drawer.Description>
            {children}
          </Drawer.Popup>
        </Drawer.Viewport>
      </Drawer.Portal>
    </Drawer.Root>
  );
}

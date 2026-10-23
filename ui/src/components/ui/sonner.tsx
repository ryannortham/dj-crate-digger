"use client";

import {
  CircleCheckIcon,
  InfoIcon,
  Loader2Icon,
  OctagonXIcon,
  TriangleAlertIcon,
} from "lucide-react";
import { useTheme } from "next-themes";
import { Toaster as Sonner, type ToasterProps } from "sonner";

const Toaster = ({ style, toastOptions, ...props }: ToasterProps) => {
  const { theme = "system" } = useTheme();

  return (
    <Sonner
      theme={theme as ToasterProps["theme"]}
      className="toaster group"
      icons={{
        success: <CircleCheckIcon className="size-4" />,
        info: <InfoIcon className="size-4" />,
        warning: <TriangleAlertIcon className="size-4" />,
        error: <OctagonXIcon className="size-4" />,
        loading: <Loader2Icon className="size-4 animate-spin" />,
      }}
      style={
        {
          "--normal-bg": "var(--popover)",
          "--normal-text": "var(--foreground)",
          "--normal-border": "var(--border)",
          "--border-radius": "var(--radius)",
          fontFamily: "var(--font-sans)",
          transitionDuration: "var(--motion-content)",
          transitionTimingFunction: "var(--ease-standard)",
          ...style,
        } as React.CSSProperties
      }
      toastOptions={{
        ...toastOptions,
        actionButtonStyle: {
          background: "var(--toast-action-background, var(--secondary))",
          color: "var(--foreground)",
          borderRadius: "var(--radius-md)",
          height: "calc(var(--spacing) * 8)",
          paddingInline: "calc(var(--spacing) * 3)",
          fontFamily: "inherit",
          fontSize: "var(--text-sm)",
          ...toastOptions?.actionButtonStyle,
        },
        style: {
          fontSize: "var(--text-sm)",
          transitionDuration: "var(--motion-content)",
          transitionTimingFunction: "var(--ease-standard)",
          animationDuration: "var(--motion-content)",
          animationTimingFunction: "var(--ease-standard)",
          ...toastOptions?.style,
        },
      }}
      {...props}
    />
  );
};

export { Toaster };

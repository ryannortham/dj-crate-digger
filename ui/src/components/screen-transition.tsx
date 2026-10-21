import { ViewTransition, type ReactElement } from "react";

// Wrap the workspace that stays the same size across routes, including its
// optional side panels. Capturing a resizing child scales the outgoing image.
export function ScreenTransition({ children }: { children: ReactElement }) {
  return (
    <ViewTransition name="workspace" default="none" update="screen-transition">
      {children}
    </ViewTransition>
  );
}

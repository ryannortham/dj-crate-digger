import type { ComponentProps } from "react";
import { ButtonGroup } from "@/components/ui/button-group";
import { cn } from "@/lib/utils";
import "./text-input-group.css";

export function TextInputGroup({
  className,
  ...props
}: ComponentProps<typeof ButtonGroup>) {
  return (
    <ButtonGroup className={cn("text-input-group", className)} {...props} />
  );
}

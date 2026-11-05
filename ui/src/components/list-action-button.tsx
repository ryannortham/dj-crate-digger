import type { ComponentProps } from "react";
import { Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import "./editable-list.css";

export function ListActionButton({
  kind,
  className,
  ...props
}: Omit<ComponentProps<typeof Button>, "children" | "variant" | "size"> & {
  kind: "add" | "remove";
}) {
  const Icon = kind === "add" ? Plus : X;
  return (
    <Button
      type="button"
      {...props}
      variant="outline"
      size="icon"
      className={cn("list-action-button", className)}
    >
      <Icon />
    </Button>
  );
}

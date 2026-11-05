import type { ComponentProps } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function FieldActionButton({
  className,
  ...props
}: Omit<ComponentProps<typeof Button>, "variant" | "size">) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className={cn(
        "field-action-button h-full rounded-none text-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}

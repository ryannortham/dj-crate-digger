import type { ComponentProps } from "react";
import { RadioGroup } from "radix-ui";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { cn } from "@/lib/utils";

export function ChoiceGroup({
  children,
  className,
  orientation = "horizontal",
  style,
  ...props
}: ComponentProps<typeof RadioGroup.Root>) {
  return (
    <RadioGroup.Root asChild orientation={orientation} {...props}>
      <ButtonGroup
        role="radiogroup"
        orientation={orientation}
        className={cn("setting-choices", className)}
        style={style}
      >
        {children}
      </ButtonGroup>
    </RadioGroup.Root>
  );
}

export function Choice({
  children,
  value,
  className,
  ...props
}: ComponentProps<typeof Button> & { value: string }) {
  return (
    <RadioGroup.Item value={value} asChild>
      <Button
        variant="ghost"
        className={cn("setting-choice", className)}
        {...props}
      >
        {children}
      </Button>
    </RadioGroup.Item>
  );
}

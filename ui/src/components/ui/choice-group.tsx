import type { ComponentProps } from "react";
import { RadioGroup } from "radix-ui";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { cn } from "@/lib/utils";

export function ChoiceGroup({
  children,
  className,
  style,
  ...props
}: ComponentProps<typeof RadioGroup.Root>) {
  return (
    <RadioGroup.Root asChild orientation="horizontal" {...props}>
      <ButtonGroup
        role="radiogroup"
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
        variant="outline"
        className={cn("setting-choice", className)}
        {...props}
      >
        {children}
      </Button>
    </RadioGroup.Item>
  );
}

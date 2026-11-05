import type { ComponentProps } from "react";
import { RadioGroup } from "radix-ui";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";

type Props = Omit<
  ComponentProps<typeof RadioGroup.Root>,
  "value" | "onValueChange" | "children"
> & {
  value: number;
  options?: readonly (readonly [number, string])[];
  onValueChange: (value: number) => void;
  multiline?: boolean;
};

export function SettingChoices({
  value,
  options = [],
  onValueChange,
  multiline = false,
  ...props
}: Props) {
  return (
    <RadioGroup.Root
      asChild
      orientation="horizontal"
      {...props}
      value={String(value)}
      onValueChange={(next) => onValueChange(Number(next))}
    >
      <ButtonGroup
        role="radiogroup"
        className="setting-choices"
        style={{
          gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))`,
        }}
      >
        {options.map(([option, label]) => (
          <RadioGroup.Item key={option} value={String(option)} asChild>
            <Button
              variant="outline"
              className="setting-choice"
              style={multiline ? { height: "auto" } : undefined}
              onClick={() => onValueChange(option)}
            >
              {label}
            </Button>
          </RadioGroup.Item>
        ))}
      </ButtonGroup>
    </RadioGroup.Root>
  );
}

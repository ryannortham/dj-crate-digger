import type { ComponentProps } from "react";
import { Choice, ChoiceGroup } from "@/components/ui/choice-group";

type Props = Omit<
  ComponentProps<typeof ChoiceGroup>,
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
    <ChoiceGroup
      {...props}
      value={String(value)}
      onValueChange={(next) => onValueChange(Number(next))}
      style={{
        gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))`,
      }}
    >
      {options.map(([option, label]) => (
        <Choice
          key={option}
          value={String(option)}
          style={multiline ? { height: "auto" } : undefined}
          onClick={() => {
            if (option === value) onValueChange(option);
          }}
        >
          {label}
        </Choice>
      ))}
    </ChoiceGroup>
  );
}

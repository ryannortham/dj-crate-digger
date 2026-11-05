import {
  useLayoutEffect,
  useRef,
  type ComponentProps,
  type ReactNode,
} from "react";
import { cn } from "@/lib/utils";
import { TextInputGroup } from "@/components/text-input-group";
import { ButtonGroup } from "@/components/ui/button-group";
import { Item, ItemContent, ItemGroup } from "@/components/ui/item";
import {
  Accordion,
  AccordionItem,
  AccordionTrigger,
  AccordionContent,
} from "@/components/ui/accordion";
import { ListActionButton } from "@/components/list-action-button";
import "./editable-list.css";

export { ListActionButton };

export function EditableList({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("editable-list", className)} {...props} />;
}

export function EditableListRows({
  className,
  ...props
}: ComponentProps<typeof ItemGroup>) {
  return (
    <ItemGroup className={cn("editable-list-rows", className)} {...props} />
  );
}

export function EditableListItem({
  className,
  ...props
}: ComponentProps<typeof Item>) {
  return (
    <Item
      size="sm"
      className={cn("editable-list-item", className)}
      {...props}
    />
  );
}

export function EditableListRow({
  className,
  action,
  children,
  ...props
}: ComponentProps<typeof ButtonGroup> & { action: ReactNode }) {
  return (
    <ButtonGroup className={cn("editable-list-row", className)} {...props}>
      <ItemContent className="min-w-0 break-words">{children}</ItemContent>
      {action}
    </ButtonGroup>
  );
}

export function EditableListAddRow({
  className,
  ...props
}: ComponentProps<"form">) {
  return (
    <form
      className={cn("editable-list-form editable-list-add-row", className)}
      {...props}
    />
  );
}

export function EditableListAddField({
  className,
  children,
  actionLabel,
  disabled,
  invalid,
  ...props
}: Omit<ComponentProps<typeof ButtonGroup>, "aria-label"> & {
  actionLabel: string;
  disabled?: boolean;
  invalid?: boolean;
}) {
  return (
    <TextInputGroup
      className={cn("editable-list-add-group", className)}
      aria-label={actionLabel}
      {...props}
    >
      {children}
      <ListActionButton
        kind="add"
        type="submit"
        aria-label={actionLabel}
        disabled={disabled}
        aria-invalid={invalid || undefined}
      />
    </TextInputGroup>
  );
}

export function EditableListTree({
  className,
  ...props
}: ComponentProps<"ul">) {
  return <ul className={cn("editable-list-tree", className)} {...props} />;
}

export function EditableListBranch(props: ComponentProps<"li">) {
  return <li {...props} />;
}

export function EditableListTreeAdd({
  className,
  ...props
}: ComponentProps<"div">) {
  return <div className={cn("editable-list-tree-add", className)} {...props} />;
}

export function EditableListGroups({
  className,
  children,
  ...props
}: ComponentProps<typeof Accordion>) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const group = ref.current;
    if (!group) return;
    function measure() {
      if (!group?.isConnected) return;
      const context = document.createElement("canvas").getContext("2d");
      if (!context) return;
      let nameWidth = 0;
      let variantsWidth = 0;
      for (const heading of group.querySelectorAll(".editable-list-heading")) {
        const name = heading.firstElementChild?.firstElementChild;
        if (!name) continue;
        const style = getComputedStyle(name);
        context.font = style.font;
        context.letterSpacing = style.letterSpacing;
        nameWidth = Math.max(
          nameWidth,
          context.measureText(name.textContent ?? "").width +
            parseFloat(style.paddingLeft) +
            parseFloat(style.paddingRight) +
            parseFloat(style.borderLeftWidth) +
            parseFloat(style.borderRightWidth),
        );
        const statistic = heading.querySelector(".editable-list-stat");
        if (statistic) {
          const width = Array.from(statistic.children).reduce(
            (sum, child) => sum + child.getBoundingClientRect().width,
            parseFloat(getComputedStyle(statistic).columnGap),
          );
          variantsWidth = Math.max(variantsWidth, width);
        }
      }
      group.style.setProperty(
        "--editable-list-name-width",
        `${Math.ceil(nameWidth)}px`,
      );
      group.style.setProperty(
        "--editable-list-variants-width",
        `${Math.ceil(variantsWidth)}px`,
      );
    }
    measure();
    void document.fonts.ready.then(measure);
  }, [children]);
  return (
    <Accordion
      ref={ref}
      className={cn("editable-list-groups", className)}
      {...props}
    >
      {children}
    </Accordion>
  );
}

export function EditableListGroup({
  className,
  ...props
}: ComponentProps<typeof AccordionItem>) {
  return (
    <AccordionItem
      className={cn("editable-list-group", className)}
      {...props}
    />
  );
}

export function EditableListTrigger({
  className,
  children,
  ...props
}: ComponentProps<typeof AccordionTrigger>) {
  return (
    <AccordionTrigger
      className={cn("editable-list-trigger", className)}
      {...props}
    >
      {children}
    </AccordionTrigger>
  );
}

export function EditableListContent({
  className,
  ...props
}: ComponentProps<typeof AccordionContent>) {
  return (
    <AccordionContent
      className={cn("editable-list-content", className)}
      {...props}
    />
  );
}

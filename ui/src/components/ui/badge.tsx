import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";
import { Slot } from "radix-ui";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

const badgeVariants = cva(
  "inline-flex w-fit min-w-0 max-w-full shrink-0 items-center justify-center gap-1 overflow-hidden rounded-full border border-transparent px-2 py-0.5 text-xs font-medium whitespace-nowrap transition-[color,box-shadow] focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 [&>svg]:shrink-0 [&>svg]:pointer-events-none [&>svg]:size-3",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground [a&]:hover:bg-primary/90",
        secondary:
          "bg-secondary text-secondary-foreground [a&]:hover:bg-secondary-hover",
        destructive:
          "bg-destructive text-white focus-visible:ring-destructive/20 dark:bg-destructive/60 dark:focus-visible:ring-destructive/40 [a&]:hover:bg-destructive/90",
        outline:
          "border-border text-foreground [a&]:hover:bg-accent [a&]:hover:text-accent-foreground",
        plain: "rounded-none",
        ghost: "[a&]:hover:bg-accent [a&]:hover:text-accent-foreground",
        link: "text-primary underline-offset-4 [a&]:hover:underline",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
);

function Badge({
  className,
  variant = "default",
  asChild = false,
  children,
  ...props
}: React.ComponentProps<"span"> &
  VariantProps<typeof badgeVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot.Root : "span";

  const element = React.useRef<HTMLElement>(null);
  const [open, setOpen] = React.useState(false);
  const [label, setLabel] = React.useState("");
  const truncateText = (content: React.ReactNode) =>
    React.Children.map(content, (child) =>
      typeof child === "string" || typeof child === "number" ? (
        <span data-slot="badge-label" className="min-w-0 truncate">
          {child}
        </span>
      ) : (
        child
      ),
    );
  const content =
    asChild && React.isValidElement<{ children?: React.ReactNode }>(children)
      ? React.cloneElement(children, {
          children: truncateText(children.props.children),
        })
      : truncateText(children);

  return (
    <Tooltip
      open={open}
      onOpenChange={(next) => {
        const badge = element.current;
        const clipped =
          badge &&
          [
            ...badge.querySelectorAll<HTMLElement>('[data-slot="badge-label"]'),
          ].some((text) => text.scrollWidth > text.clientWidth);
        if (next && clipped) setLabel(badge.textContent ?? "");
        setOpen(!!(next && clipped));
      }}
    >
      <TooltipTrigger
        asChild
        ref={(node) => {
          element.current = node;
        }}
      >
        <Comp
          data-slot="badge"
          data-variant={variant}
          className={cn(badgeVariants({ variant }), className)}
          {...props}
        >
          {content}
        </Comp>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}

export { Badge, badgeVariants };

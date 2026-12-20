import { useRef } from "react";
import { Button } from "@/components/ui/button";
import {
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogTitle,
} from "@/components/ui/dialog";

export function YesNoQuestion({
  title,
  onYes,
}: {
  title: string;
  onYes: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  return (
    <DialogContent
      aria-describedby={undefined}
      showCloseButton={false}
      className="max-h-[90dvh] overflow-y-auto text-center sm:max-w-sm"
      onOpenAutoFocus={(event) => {
        event.preventDefault();
        heading.current?.focus();
      }}
    >
      <DialogTitle ref={heading} tabIndex={-1} className="outline-none">
        {title}
      </DialogTitle>
      <DialogFooter className="grid grid-cols-2 [&_button]:min-h-(--touch-target)">
        <DialogClose asChild>
          <Button>No</Button>
        </DialogClose>
        <DialogClose asChild>
          <Button onClick={onYes}>Yes</Button>
        </DialogClose>
      </DialogFooter>
    </DialogContent>
  );
}

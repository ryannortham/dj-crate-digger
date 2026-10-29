import { toast } from "@/components/ui/toast";
import { Checkbox } from "@/components/ui/checkbox";
import { readStorage, writeStorage } from "@/lib/api";

const preferenceKey = "crate-digger-hide-autoplay-hint";

export function showAutoplayToast() {
  if (readStorage(preferenceKey) === "true") return;
  toast.add({
    title: "Enable browser autoplay to resume after refresh.",
    id: "autoplay-blocked",
    description: (
      <label
        htmlFor="hide-autoplay-hint"
        className="mt-2 flex w-fit cursor-pointer items-center gap-2 text-xs font-normal text-muted-foreground"
      >
        <Checkbox
          id="hide-autoplay-hint"
          onCheckedChange={(checked) =>
            writeStorage(preferenceKey, String(checked === true))
          }
        />
        Don’t show again
      </label>
    ),
  });
}

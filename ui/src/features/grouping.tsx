import { MobilePanel } from "@/components/screen";
import { Names } from "@/features/names";
import { Genres } from "@/features/genres";

export function Grouping() {
  return (
    <MobilePanel variant="stack" className="grouping-settings">
      <Names />
      <Genres />
    </MobilePanel>
  );
}

import { Names } from "@/features/names";
import { Genres } from "@/features/genres";

export function Grouping() {
  return (
    <div className="grouping-settings">
      <Names />
      <Genres />
    </div>
  );
}

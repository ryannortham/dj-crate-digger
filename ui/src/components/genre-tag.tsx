import type { ComponentProps } from "react";
import { Badge } from "@/components/ui/badge";

/** The visible genre label stays compact inside larger selection targets. */
export function GenreTag(props: Omit<ComponentProps<typeof Badge>, "variant">) {
  return <Badge {...props} variant="secondary" data-genre-tag />;
}

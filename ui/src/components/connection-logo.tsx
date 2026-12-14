import { Plug } from "lucide-react";
import mcp from "@/assets/mcp.svg";
import openai from "@/assets/openai.svg";
import rekordbox from "@/assets/rekordbox.svg";
import { ProviderIcon } from "@/components/provider-icon";

const logos = new Map([
  ["mcp", mcp],
  ["rekordbox", rekordbox],
  ["openai_decisions", openai],
]);

export function ConnectionLogo({ name }: { name: string }) {
  const logo = logos.get(name);
  if (logo)
    return (
      <span
        aria-hidden="true"
        data-connection-logo={name}
        className="size-6 shrink-0 bg-current"
        style={{
          maskImage: `url("${logo}")`,
          maskSize: "contain",
          maskPosition: "center",
          maskRepeat: "no-repeat",
        }}
      />
    );
  if (["tidal", "beatport", "soundcloud"].includes(name))
    return <ProviderIcon provider={name} className="size-6 shrink-0" />;
  return <Plug className="size-6 shrink-0" aria-hidden="true" />;
}

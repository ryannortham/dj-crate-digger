import { MobilePanel } from "@/components/screen";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { useMobile } from "@/hooks/use-mobile";
import { Check, Circle } from "lucide-react";

interface Setup {
  needed: boolean;
  steps: {
    kind: string;
    name: string;
    label: string;
    configured: boolean;
  }[];
}

const setupQuery = {
  queryKey: ["status"] as const,
  queryFn: () =>
    api<{ setup?: Setup }>("/api/status", {
      headers: { Prefer: "return=minimal" },
    }),
  staleTime: 5 * 60_000,
};

export function useSetup(enabled = true) {
  return useQuery({
    ...setupQuery,
    enabled,
  });
}

export function SetupChecklist() {
  const query = useSetup();
  if (!query.data?.setup?.needed) return null;
  return (
    <MobilePanel asChild variant="content">
      <section
        className="setup-checklist mb-8 space-y-4 rounded-lg border p-5"
        aria-label="Getting started"
      >
        <h2 className="text-lg font-semibold">Get ready for your first dig</h2>
        <p className="text-sm text-muted-foreground">
          Set up your collection and assessments below. Listening connections
          and downloads are optional.
        </p>
        <ul className="space-y-2">
          {query.data.setup.steps.map((step) => {
            const Icon = step.configured ? Check : Circle;
            return (
              <li
                key={`${step.kind}/${step.name}`}
                className="flex items-center gap-3 text-sm"
              >
                <Icon className="size-4 shrink-0" aria-hidden="true" />
                <a
                  className="underline underline-offset-4"
                  href={`#connection-heading-${step.kind}-${step.name}`}
                  onClick={(event) => {
                    if (event.ctrlKey || event.metaKey) return;
                    const heading = document.getElementById(
                      event.currentTarget.hash.slice(1),
                    );
                    const button =
                      heading?.querySelector<HTMLButtonElement>("button");
                    if (!button) return;
                    event.preventDefault();
                    if (button.getAttribute("aria-expanded") === "false")
                      button.click();
                    button.focus({ preventScroll: true });
                    heading?.scrollIntoView({ block: "start" });
                  }}
                >
                  {step.label}
                </a>
                <span className="ml-auto text-muted-foreground">
                  {step.configured ? "Configured" : "Needs setup"}
                </span>
              </li>
            );
          })}
        </ul>
        <p className="text-sm text-muted-foreground">
          Use each connection test to verify access. Assessment tests use a
          small paid request.
        </p>
      </section>
    </MobilePanel>
  );
}

export function SetupPrompt({
  onConnections,
  onSkip,
}: {
  onConnections: () => void;
  onSkip: () => void;
}) {
  const mobile = useMobile();
  return (
    <section
      className="setup-prompt mx-auto max-w-xl space-y-5 py-10"
      aria-labelledby="setup-heading"
    >
      <h1 id="setup-heading" className="text-2xl font-semibold">
        Welcome to Crate Digger
      </h1>
      <p className="text-muted-foreground">
        Connect your collection and set up track assessments to prepare your
        first dig. You can add listening and downloads whenever you like.
      </p>
      <MobilePanel variant="stack">
        <Button
          variant={mobile ? "primary" : "default"}
          onClick={onConnections}
        >
          Open Connections
        </Button>
        <Button variant="ghost" className="ml-2" onClick={onSkip}>
          Set up later
        </Button>
      </MobilePanel>
    </section>
  );
}

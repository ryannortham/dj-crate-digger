import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { authRequest } from "@/lib/auth";
import { ConfirmAction, useOwnerActions } from "./owner-actions";

export function McpKey() {
  const [key, setKey] = useState("");
  const { owner, busy, run, setMessage, feedback, verification } =
    useOwnerActions({
      passwordLabel: "Crate Digger password",
      onLock: () => setKey(""),
    });
  function accessKey(action: "rotate" | "reveal") {
    void run(async () => {
      const result = await authRequest<{ key: string }>(`key/${action}`, {});
      setKey(result.key);
    });
  }
  return (
    <div className="owner-security">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          accessKey("reveal");
        }}
      >
        <p>
          Use this key as the bearer token for <code>/mcp</code> or the Crate
          Digger API.
        </p>
        {owner?.legacy_key_ignored && (
          <p>
            Crate Digger ignores the old token. Remove{" "}
            <code>CRATE_DIGGER_TOKEN</code> or its mounted file.
          </p>
        )}
        {verification}
        {key && <Input aria-label="Integration API key" readOnly value={key} />}
        <div className="security-actions">
          {key ? (
            <>
              <Button
                type="button"
                variant="primary"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await navigator.clipboard.writeText(key);
                    setMessage("API key copied.");
                  })
                }
              >
                Copy API key
              </Button>
              <Button
                type="button"
                disabled={busy}
                onClick={() => {
                  setKey("");
                  setMessage("");
                }}
              >
                Hide API key
              </Button>
            </>
          ) : (
            <Button variant="primary" disabled={busy}>
              Reveal API key
            </Button>
          )}
          <ConfirmAction
            disabled={busy}
            trigger="Regenerate API key"
            title="Regenerate API key?"
            description="The old key will stop working immediately. Replace it in every MCP and API client."
            action="Regenerate"
            onConfirm={() => accessKey("rotate")}
          />
        </div>
        {feedback}
      </form>
    </div>
  );
}

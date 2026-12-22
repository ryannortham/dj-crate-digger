import { MobilePanel } from "@/components/screen";
import { ErrorDetails } from "@/components/error-details";
import { conciseErrorMessage } from "@/lib/format";
import { SettingsDisclosure } from "@/components/settings-disclosure";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, apiResponse, json, queryClient } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";

type Library = {
  collection_id: string;
  label: string;
  available: boolean;
  error: string | null;
};
type Instance = {
  id: string;
  collection_id: string;
  enabled: number;
  last_capture: string | null;
  error: string | null;
  replaces_plugin: string | null;
};
type Host = {
  id: string;
  label: string;
  address: string | null;
  status: string;
  error: string | null;
  collections: Library[];
  instances: Instance[];
  certificate_expires_at: string;
  certificate_expiring: boolean;
};
type Listing = {
  hosts: Host[];
  local_collections: string[];
  installers: string[];
};
const installerLabels: Record<string, string> = {
  "macos-arm64": "Mac (Apple silicon)",
  macos: "macOS",
  windows: "Windows",
};
// Non-secret address/selection drafts survive navigation without saving unrelated fields.
const drafts = new Map<string, { address: string; selected: string[] }>();

function HostCard({
  host,
  locals,
  refresh,
}: {
  host: Host;
  locals: string[];
  refresh: () => void;
}) {
  const [draft, setDraft] = useState(
    () =>
      drafts.get(host.id) ?? {
        address: host.address ?? "https://",
        selected: host.instances.map((item) => item.collection_id),
      },
  );
  const [tested, setTested] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [local, setLocal] = useState(locals[0] ?? "");
  const [rehearsed, setRehearsed] = useState(false);
  const change = (next: typeof draft) => {
    drafts.set(host.id, next);
    setDraft(next);
    setTested(false);
    setRehearsed(false);
  };
  const run = async (action: () => Promise<unknown>, success: string) => {
    setBusy(true);
    setMessage("");
    try {
      await action();
      setMessage(success);
      refresh();
    } catch (error) {
      setMessage(
        conciseErrorMessage(
          error instanceof Error ? error.message : String(error),
        ),
      );
    } finally {
      setBusy(false);
    }
  };
  const active = ["registered", "connected"].includes(host.status);
  return (
    <MobilePanel
      variant="content"
      className="collection-host space-y-3 rounded-lg border p-4"
    >
      <h3 className="font-semibold">{host.label}</h3>
      <p>
        {host.status === "revocation_pending"
          ? "Disconnected · remote revocation pending"
          : host.status === "revoked"
            ? "Disconnected · remote access revoked"
            : host.status === "connected"
              ? "Connected"
              : "Ready to set up"}
      </p>
      {host.error && <ErrorDetails compact>{host.error}</ErrorDetails>}
      {host.certificate_expiring && (
        <p role="status">
          Host certificate expires{" "}
          {new Date(host.certificate_expires_at).toLocaleDateString()}.
          Disconnect and pair again before it expires.
        </p>
      )}
      {active && (
        <>
          <label className="block space-y-2">
            Reachable host address
            <Input
              aria-label={`Address for ${host.label}`}
              value={draft.address}
              onChange={(event) =>
                change({ ...draft, address: event.target.value })
              }
              placeholder="https://host.docker.internal:8743"
            />
          </label>
          <p className="text-sm text-muted-foreground">
            Use an address reachable from the container. Keep the host service
            on your private network.
          </p>
          <Button
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await api(
                  `/api/collection-hosts/${host.id}/test`,
                  json("POST", { address: draft.address }),
                );
                setTested(true);
              }, "Connection verified. Choose libraries, then save.")
            }
          >
            Test
          </Button>
          {host.collections.map((library) => (
            <label
              key={library.collection_id}
              className="flex items-center gap-2"
            >
              <Checkbox
                checked={draft.selected.includes(library.collection_id)}
                onCheckedChange={(checked) => {
                  const next = {
                    ...draft,
                    selected: checked
                      ? [...draft.selected, library.collection_id]
                      : draft.selected.filter(
                          (id) => id !== library.collection_id,
                        ),
                  };
                  drafts.set(host.id, next);
                  setDraft(next);
                  setRehearsed(false);
                }}
              />
              {library.label}
              {!library.available && " · unavailable"}
            </label>
          ))}
          <Button
            disabled={busy || !tested || !draft.selected.length || !!local}
            onClick={() =>
              void run(
                () =>
                  api(
                    `/api/collection-hosts/${host.id}/save`,
                    json("POST", {
                      address: draft.address,
                      collections: draft.selected,
                    }),
                  ),
                "Saved. These libraries will import on the next collection sync.",
              )
            }
          >
            Save selected libraries
          </Button>
          <p className="text-sm text-muted-foreground">
            Deselecting here does not remove imported ownership. Disable an
            imported library explicitly below.
          </p>
          {locals.length > 0 && (
            <div className="space-y-2">
              <label>
                Replace existing local collection
                <select
                  aria-label="Local collection to migrate"
                  value={local}
                  onChange={(event) => {
                    setLocal(event.target.value);
                    setRehearsed(false);
                  }}
                  className="ml-2 rounded border bg-background p-2"
                >
                  <option value="">Add a separate library</option>
                  {locals.map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </select>
              </label>
              <div className="migration-actions flex gap-2">
                <Button
                  disabled={
                    busy || !local || !tested || draft.selected.length !== 1
                  }
                  onClick={() =>
                    void run(async () => {
                      await api(
                        `/api/collection-hosts/${host.id}/migrate`,
                        json("POST", {
                          local,
                          collection_id: draft.selected[0],
                          dry_run: true,
                        }),
                      );
                      setRehearsed(true);
                    }, "Rehearsal passed. Apply will back up the database and preserve collection identity.")
                  }
                >
                  Rehearse migration
                </Button>
                <Button
                  disabled={busy || !rehearsed}
                  onClick={() =>
                    void run(
                      () =>
                        api(
                          `/api/collection-hosts/${host.id}/migrate`,
                          json("POST", {
                            local,
                            collection_id: draft.selected[0],
                            dry_run: false,
                          }),
                        ),
                      "Migration applied. The local adapter has been replaced.",
                    )
                  }
                >
                  Apply migration
                </Button>
              </div>
            </div>
          )}
        </>
      )}
      {host.instances.map((instance) => (
        <div key={instance.id} className="space-y-2 text-sm">
          <p className="wrap-anywhere">
            {host.collections.find(
              (library) => library.collection_id === instance.collection_id,
            )?.label ?? instance.id}{" "}
            · {instance.enabled ? "Selected" : "Disabled"}
            <span className="block text-muted-foreground">
              {instance.last_capture ? (
                <>
                  Last import:{" "}
                  <time className="fact-value" dateTime={instance.last_capture}>
                    {new Date(instance.last_capture).toLocaleString("en-GB", {
                      dateStyle: "medium",
                      timeStyle: "medium",
                    })}
                  </time>
                </>
              ) : (
                "Not imported yet"
              )}
            </span>
          </p>
          {instance.error && (
            <ErrorDetails compact>{instance.error}</ErrorDetails>
          )}
          <Button
            size="sm"
            disabled={busy}
            onClick={() => {
              if (
                instance.enabled &&
                !window.confirm(
                  "Disable this library and remove its ownership contribution? Imported history is retained.",
                )
              )
                return;
              void run(
                () =>
                  api(
                    `/api/collection-hosts/instances/${instance.id}`,
                    json("PATCH", {
                      enabled: !instance.enabled,
                      confirmed: true,
                    }),
                  ),
                "Library selection updated.",
              );
            }}
          >
            {instance.enabled ? "Disable library" : "Enable library"}
          </Button>
          {instance.replaces_plugin && (
            <Button
              size="sm"
              disabled={busy}
              onClick={() =>
                void run(
                  () =>
                    api(
                      `/api/collection-hosts/instances/${instance.id}/rollback`,
                      json("POST", {}),
                    ),
                  "Local adapter restored; imported tracks and reviews retained.",
                )
              }
            >
              Restore local adapter
            </Button>
          )}
        </div>
      ))}
      {active && (
        <Button
          disabled={busy}
          onClick={() =>
            void run(
              () =>
                api(
                  `/api/collection-hosts/${host.id}/disconnect`,
                  json("POST", {}),
                ),
              "Disconnected locally. Remote revocation will retry if the host is offline.",
            )
          }
        >
          Disconnect
        </Button>
      )}
      {!active && (
        <p className="text-sm">
          To reconnect or replace an expired certificate, add this host again
          with a new pairing file.
        </p>
      )}
      {host.status === "revocation_pending" && (
        <div className="space-y-2">
          <label>
            Current host address
            <Input
              value={draft.address}
              onChange={(event) =>
                change({ ...draft, address: event.target.value })
              }
            />
          </label>
          <Button
            disabled={busy}
            onClick={() =>
              void run(
                () =>
                  api(
                    `/api/collection-hosts/${host.id}/revocation-address`,
                    json("POST", { address: draft.address }),
                  ),
                "Revocation will retry at this address.",
              )
            }
          >
            Retry revocation at this address
          </Button>
        </div>
      )}
      {message && <p role="status">{message}</p>}
    </MobilePanel>
  );
}

export function CollectionHosts() {
  const query = useQuery({
    queryKey: ["collection-hosts"],
    queryFn: () => api<Listing>("/api/collection-hosts"),
    refetchInterval: 5000,
  });
  const [message, setMessage] = useState("");
  async function pair() {
    try {
      const response = await apiResponse(
        "/api/collection-hosts/pairing",
        json("POST", { origin: window.location.origin }),
      );
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "crate-digger-pairing.json";
      link.click();
      URL.revokeObjectURL(url);
      setMessage(
        "Pairing file downloaded. Open it with the native collection host within 15 minutes. This host will appear here after registration.",
      );
    } catch (error) {
      setMessage(
        conciseErrorMessage(
          error instanceof Error ? error.message : String(error),
        ),
      );
    }
  }
  const setup = (
    <>
      <p>
        Connect the computer holding your music library. Install the native
        host, then open the temporary pairing file on that computer.
      </p>
      {query.data?.installers.map((platform) => (
        <div key={platform} className="flex flex-wrap items-center gap-3">
          <Button asChild>
            <a href={`/api/collection-hosts/installers/${platform}`}>
              Download {installerLabels[platform] ?? platform}
            </a>
          </Button>
          {platform.startsWith("macos-") && (
            <a
              href={`/api/collection-hosts/installers/${platform}?checksum=true`}
              className="text-sm underline"
              aria-label={`Checksum for ${installerLabels[platform] ?? platform}`}
            >
              Checksum
            </a>
          )}
        </div>
      ))}
      {query.data && !query.data.installers.length && (
        <p className="text-sm text-muted-foreground">
          Native installers are not bundled with this build. Use the host
          package supplied with your release.
        </p>
      )}
      <Button onClick={() => void pair()}>Add collection host</Button>
      {message && <p role="status">{message}</p>}
      {query.error && !query.data && (
        <Button onClick={() => void query.refetch()}>Retry</Button>
      )}
    </>
  );
  return (
    <MobilePanel variant="stack" asChild>
      <section
        className="connection-section space-y-4"
        aria-label="Collection hosts"
      >
        <h2
          id="collection-hosts-heading"
          tabIndex={-1}
          className="scroll-mt-8 text-xl font-semibold"
        >
          Collection hosts
        </h2>
        <SettingsDisclosure title="Set up a computer">
          <div className="space-y-4">{setup}</div>
        </SettingsDisclosure>
        {query.data?.hosts.map((host) => (
          <HostCard
            key={host.id}
            host={host}
            locals={query.data.local_collections}
            refresh={() => {
              void query.refetch();
              void queryClient.invalidateQueries({ queryKey: ["status"] });
              void queryClient.invalidateQueries({
                queryKey: ["integrations"],
              });
            }}
          />
        ))}
      </section>
    </MobilePanel>
  );
}

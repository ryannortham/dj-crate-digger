import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Folder, FolderOpen, LoaderCircle } from "lucide-react";
import { api } from "@/lib/api";
import type { ConnectionField, Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { FieldActionButton } from "@/components/field-action-button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Dialog, DialogFooter, DialogTrigger } from "@/components/ui/dialog";
import { MobileListRow } from "@/components/mobile-list-row";
import { useMobile } from "@/hooks/use-mobile";
import { pageState } from "@/hooks/use-phone-navigation";
import {
  MobilePanel,
  ScreenDialogContent,
  useScreenDialog,
} from "@/components/screen";

type Directory = { name: string; path: string };
export const RevealFolderTrigger = createContext<(() => void) | null>(null);
interface FolderListing {
  path: string;
  parent: string | null;
  breadcrumbs: Directory[];
  directories: Directory[];
}

export function FolderPicker({
  integration,
  field,
  onSelect,
}: {
  integration: Integration;
  field: ConnectionField;
  onSelect: (path: string) => void;
}) {
  const compact = useMobile();
  const [open, setOpen] = useScreenDialog(
    [integration.kind, integration.name, field.key].join("/"),
  );
  const triggerRef = useRef<HTMLButtonElement>(null);
  const restoringFocus = useRef(false);
  // Back from Settings can remount this dialog before its parent panel is open.
  const revealTrigger = useContext(RevealFolderTrigger);
  useEffect(() => {
    if (compact && open) revealTrigger?.();
  }, [compact, open, revealTrigger]);
  const [folder, setFolder] = useState(() =>
    compact && open ? pageState()?.folder : undefined,
  );
  const { path, back } = folder ?? {};
  const query = useQuery({
    queryKey: [
      "connection-folders",
      integration.kind,
      integration.name,
      field.key,
      path,
    ],
    queryFn: () => {
      const params = new URLSearchParams({ field: field.key });
      if (path !== undefined) params.set("path", path);
      return api<FolderListing>(
        `/api/integrations/${integration.kind}/${integration.name}/folders?${params}`,
      );
    },
    enabled: open,
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const navigate = (next: string) => {
    const folder = { path: next, back: query.data?.path };
    setFolder(folder);
    if (compact) history.replaceState({ ...pageState(), folder }, "");
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        setOpen(value);
        if (value) setFolder(undefined);
      }}
    >
      <DialogTrigger asChild>
        <FieldActionButton
          ref={triggerRef}
          onFocus={(event) => {
            if (restoringFocus.current) event.preventDefault();
          }}
          disabled={field.readonly}
          aria-label={`Browse ${field.label.toLocaleLowerCase()}`}
          tooltip="Browse Folders"
        >
          <FolderOpen className="size-4" />
        </FieldActionButton>
      </DialogTrigger>
      <ScreenDialogContent
        title={
          "Select " +
          field.label.replace(/\b\w/g, (letter) => letter.toUpperCase())
        }
        className="max-h-[calc(100dvh-2rem)] overflow-y-auto border-0 font-sans text-sm sm:max-w-3xl"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          restoringFocus.current = true;
          triggerRef.current?.focus();
          restoringFocus.current = false;
        }}
      >
        <FolderNavigation
          listing={query.data}
          onNavigate={navigate}
          busy={query.isFetching}
        />
        <ScrollArea
          type={compact ? "scroll" : "auto"}
          className={
            compact
              ? undefined
              : "h-[min(55dvh,28rem)] rounded-md bg-muted/50 p-2"
          }
          aria-busy={query.isFetching}
        >
          <FolderContents
            listing={query.data}
            loading={query.isFetching}
            error={query.error}
            onNavigate={navigate}
          />
        </ScrollArea>
        {query.error && (
          <div className="flex gap-2">
            {back && (
              <Button variant="ghost" onClick={() => navigate(back)}>
                Go Back
              </Button>
            )}
            <Button variant="ghost" onClick={() => void query.refetch()}>
              Retry
            </Button>
          </div>
        )}
        <DialogFooter>
          <Button
            disabled={!query.data || query.isFetching || query.isError}
            onClick={() => {
              if (!query.data) return;
              onSelect(query.data.path);
              setOpen(false);
            }}
          >
            Select Folder
          </Button>
        </DialogFooter>
      </ScreenDialogContent>
    </Dialog>
  );
}

function FolderNavigation({
  listing,
  busy,
  onNavigate,
}: {
  listing?: FolderListing;
  busy: boolean;
  onNavigate: (path: string) => void;
}) {
  return (
    <nav aria-label="Folder path" className="max-h-24 min-w-0 overflow-y-auto">
      <ol className="flex flex-wrap items-center gap-0.5">
        {listing?.breadcrumbs.map((folder) => (
          <li key={folder.path} className="flex min-w-0 items-center gap-0.5">
            {folder.path === listing.path ? (
              <span
                aria-current="location"
                className="min-w-0 break-all px-1 py-1 text-foreground"
              >
                {folder.name}
              </span>
            ) : (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-auto max-w-full whitespace-normal break-all px-1 py-1 font-normal text-muted-foreground"
                  disabled={busy}
                  onClick={() => onNavigate(folder.path)}
                >
                  {folder.name}
                </Button>
                <ChevronRight
                  className="size-3 text-muted-foreground"
                  aria-hidden="true"
                />
              </>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}

function FolderContents({
  listing,
  loading,
  error,
  onNavigate,
}: {
  listing?: FolderListing;
  loading: boolean;
  error: Error | null;
  onNavigate: (path: string) => void;
}) {
  const compact = useMobile();
  if (loading)
    return (
      <p
        className="flex items-center gap-2 px-2 py-4 text-sm text-muted-foreground"
        role="status"
      >
        <LoaderCircle className="size-4 motion-safe:animate-spin" />
        Loading folders…
      </p>
    );
  if (error)
    return (
      <p role="alert" className="px-2 py-4 text-sm text-destructive">
        {error.message}
      </p>
    );
  const folders = listing?.directories || [];
  if (!folders.length)
    return (
      <p className="px-2 py-4 text-sm text-muted-foreground">No subfolders.</p>
    );
  return (
    <MobilePanel variant="list" asChild>
      <ul aria-label="Folders">
        {folders.map((folder) => (
          <li key={folder.path}>
            {compact ? (
              <MobileListRow
                variant="icon"
                title={folder.name}
                leading={<Folder className="text-primary" aria-hidden="true" />}
                aria-label={`Open ${folder.name}`}
                onClick={() => onNavigate(folder.path)}
              >
                <span className="line-clamp-2 leading-tight wrap-anywhere">
                  {folder.name}
                </span>
              </MobileListRow>
            ) : (
              <Button
                variant="ghost"
                className="h-auto min-h-10 w-full justify-start px-2 py-2 text-left text-sm font-normal"
                aria-label={`Open ${folder.name}`}
                onClick={() => onNavigate(folder.path)}
              >
                <Folder className="size-4 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 whitespace-normal break-all">
                  {folder.name}
                </span>
                <ChevronRight
                  className="size-4 shrink-0 text-muted-foreground"
                  aria-hidden="true"
                />
              </Button>
            )}
          </li>
        ))}
      </ul>
    </MobilePanel>
  );
}

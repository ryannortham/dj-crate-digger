import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  AudioLines,
  ChevronLeft,
  ChevronRight,
  Headphones,
  ListMusic,
  Moon,
  Search,
  Settings2,
  Sun,
  Users,
} from "lucide-react";
import { useDefaultLayout, usePanelRef } from "react-resizable-panels";
import { ThemeProvider, useTheme } from "next-themes";
import { queryClient, readStorage, writeStorage } from "@/lib/api";
import { flushDrafts } from "@/lib/autosave";
import type { Run, Track, View } from "@/lib/types";
import { useMobile } from "@/hooks/use-mobile";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable";
import { Toaster } from "@/components/ui/sonner";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
const Connections = lazy(() =>
  import("@/features/connections").then((module) => ({
    default: module.Connections,
  })),
);
const Discovery = lazy(() =>
  import("@/features/discovery").then((module) => ({
    default: module.Discovery,
  })),
);
const Dig = lazy(() =>
  import("@/features/dig").then((module) => ({ default: module.Dig })),
);
import { People } from "@/features/people";
import { Activity, RunBanner, RunsProvider, useRuns } from "@/features/runs";
import { Inspector, TrackList, useLibrary } from "@/features/library";
import { Player, usePlayback } from "@/features/playback";
import { Loading } from "@/components/shared";

const settingsViews: View[] = [
  "discovery",
  "connections",
  "activity",
  "shortcuts",
];
const viewTitles: Record<View, string> = {
  dig: "New dig",
  queue: "Recommendations",
  reviewed: "Reviewed tracks",
  people: "People",
  discovery: "Settings",
  connections: "Settings",
  activity: "Settings",
  shortcuts: "Settings",
};
const navigation = [
  ["dig", "New dig", Search],
  ["queue", "Recommendations", ListMusic],
  ["people", "People", Users],
] as const;
function readRoute() {
  const params = new URLSearchParams(location.search);
  const requested = params.get("view");
  const view = requested === "tuning" ? "discovery" : requested;
  if (requested === "tuning") {
    params.set("view", "discovery");
    history.replaceState(null, "", `?${params}`);
  }
  return {
    view: view && view in viewTitles ? (view as View) : ("dig" as View),
    person: Number(params.get("person")) || undefined,
  };
}
function useRoute() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const pop = () => setRoute(readRoute());
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, []);
  const navigate = useCallback((view: View, person?: number) => {
    void flushDrafts();
    const params = new URLSearchParams({ view });
    if (person) params.set("person", String(person));
    history.pushState(null, "", `?${params}`);
    setRoute({ view, person });
  }, []);
  return { ...route, navigate };
}
function ThemeButton({ id }: { id?: string }) {
  const { resolvedTheme, setTheme } = useTheme();
  const dark = resolvedTheme !== "light";
  return (
    <Button
      id={id}
      variant="ghost"
      size="icon"
      aria-label={dark ? "Light theme" : "Dark theme"}
      onClick={() => setTheme(dark ? "light" : "dark")}
    >
      {dark ? <Sun /> : <Moon />}
    </Button>
  );
}
function NavigationButton({
  view,
  label,
  icon: Icon,
  active,
  collapsed,
  onClick,
  id,
}: {
  view: View;
  label: string;
  icon: typeof Search;
  active: boolean;
  collapsed: boolean;
  onClick: () => void;
  id?: string;
}) {
  const button = (
    <Button
      id={id}
      data-view={view}
      aria-label={label}
      aria-current={active ? "page" : undefined}
      variant={active ? "secondary" : "ghost"}
      className={`nav-button ${active ? "active hover:bg-secondary" : ""}`}
      onClick={onClick}
    >
      <Icon className="size-4" />
      <span className={collapsed ? "sr-only" : "nav-label"}>{label}</span>
    </Button>
  );
  return collapsed ? (
    <Tooltip>
      <TooltipTrigger asChild>{button}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  ) : (
    button
  );
}
function Shortcuts() {
  return (
    <section className="settings-section">
      <h2>Keyboard shortcuts</h2>
      <h3>Browsing tracks</h3>
      <dl className="shortcut-list">
        <dt>
          <kbd>↑</kbd> / <kbd>↓</kbd>
        </dt>
        <dd>Select track</dd>
        <dt>
          <kbd>Esc</kbd>
        </dt>
        <dd>Close track details</dd>
      </dl>
      <h3>Reviewing tracks</h3>
      <dl className="shortcut-list">
        <dt>
          <kbd>L</kbd>
        </dt>
        <dd>Like</dd>
        <dt>
          <kbd>S</kbd>
        </dt>
        <dd>Skip</dd>
        <dt>
          <kbd>D</kbd>
        </dt>
        <dd>Dislike</dd>
      </dl>
      <h3>Help</h3>
      <dl className="shortcut-list">
        <dt>
          <kbd>?</kbd>
        </dt>
        <dd>Open keyboard shortcuts</dd>
      </dl>
    </section>
  );
}
function Workspace({
  view,
  person,
  navigate,
  preset,
  setPreset,
}: {
  view: View;
  person?: number;
  navigate: (view: View, person?: number) => void;
  preset?: string[];
  setPreset: (names?: string[]) => void;
}) {
  const mobile = useMobile(),
    library = useLibrary(view),
    runs = useRuns();
  const [sheet, setSheet] = useState(false),
    [autoplay, setAutoplay] = useState(0);
  const [navCollapsed, setNavCollapsed] = useState(
      readStorage("crate-digger-nav-collapsed") === "true",
    ),
    [detailCollapsed, setDetailCollapsed] = useState(
      readStorage("crate-digger-detail-collapsed") === "true",
    );
  const initialPanelSizes = useRef({
    nav: navCollapsed ? 64 : 224,
    detail: detailCollapsed ? 48 : 320,
  });
  const navRef = usePanelRef(),
    detailRef = usePanelRef();
  const listening = view === "queue" || view === "reviewed",
    settings = settingsViews.includes(view);
  const layout = useDefaultLayout({
    id: "crate-digger-panels",
    panelIds: listening
      ? ["nav", "content", "inspector-panel"]
      : ["nav", "content"],
    storage: {
      getItem: (key) => readStorage(key) || null,
      setItem: writeStorage,
    },
  });
  const playback = usePlayback(library.selected, autoplay);
  const swipeStart = useRef<{ x: number; y: number } | null>(null);
  const navigatePlayback = (offset: number) => {
    const index = library.tracks.findIndex(
      (track) => track.track_id === library.selected?.track_id,
    );
    const track = library.tracks[index + offset];
    if (track) {
      library.select(track.track_id);
      setAutoplay((value) => value + 1);
    }
  };
  const playHistory = (track: Track, items: Track[]) => {
    library.playHistory(track, items);
    setAutoplay((value) => value + 1);
  };
  const openDig = (names?: string[]) => {
    setPreset(names);
    navigate("dig");
  };
  const selectPerson = (id?: number) => navigate("people", id);
  useEffect(() => {
    setSheet(false);
  }, [mobile, view]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (
        event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        (event.target as HTMLElement).closest(
          "input,textarea,select,[contenteditable],[role=combobox],[role=slider],[role=radio],[role=tab]",
        ) ||
        document.querySelector(
          '[role="dialog"]:not([data-slot="sheet-content"]),[role="alertdialog"]',
        )
      )
        return;
      if (event.key === "?") {
        event.preventDefault();
        navigate("shortcuts");
        return;
      }
      if (!listening) return;
      if (
        ["l", "s", "d"].includes(event.key.toLowerCase()) &&
        library.selected
      ) {
        event.preventDefault();
        void library.review(
          library.selected,
          ({ l: "up", s: "dismiss", d: "down" } as const)[
            event.key.toLowerCase() as "l" | "s" | "d"
          ],
        );
      }
      if (["ArrowDown", "ArrowUp"].includes(event.key)) {
        event.preventDefault();
        const index = library.tracks.findIndex(
          (track) => track.track_id === library.selected?.track_id,
        );
        const track =
          library.tracks[
            Math.max(
              0,
              Math.min(
                library.tracks.length - 1,
                index + (event.key === "ArrowDown" ? 1 : -1),
              ),
            )
          ];
        if (track) {
          library.select(track.track_id);
          document
            .querySelector(`[data-track-id="${track.track_id}"]`)
            ?.scrollIntoView({ block: "nearest" });
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [library, listening, navigate]);
  const { load } = library;
  const refreshedRun = useRef<number | string | null>(null);
  useEffect(() => {
    if (
      runs.run?.status === "done" &&
      runs.run.kind === "sync" &&
      refreshedRun.current !== runs.run.id
    ) {
      refreshedRun.current = runs.run.id;
      void load();
    }
  }, [load, runs.run]);
  const sidebar = (
    <aside className={`sidebar ${navCollapsed && !mobile ? "collapsed" : ""}`}>
      <div className="sidebar-heading">
        <span
          className={
            navCollapsed
              ? "sr-only"
              : "text-xs font-medium text-muted-foreground"
          }
        >
          Your library
        </span>
        {!mobile && (
          <Button
            id="toggle-nav"
            variant="ghost"
            size="icon"
            aria-label={
              navCollapsed
                ? "Expand library sidebar"
                : "Collapse library sidebar"
            }
            aria-expanded={!navCollapsed}
            onClick={() =>
              navCollapsed
                ? navRef.current?.expand()
                : navRef.current?.collapse()
            }
          >
            {navCollapsed ? <ChevronRight /> : <ChevronLeft />}
          </Button>
        )}
      </div>
      <nav aria-label="Library">
        {navigation.map(([target, label, Icon]) => (
          <NavigationButton
            key={target}
            id={target === "dig" ? "sync" : undefined}
            view={target}
            label={label}
            icon={Icon}
            active={
              view === target || (target === "queue" && view === "reviewed")
            }
            collapsed={navCollapsed && !mobile}
            onClick={() => (target === "dig" ? openDig() : navigate(target))}
          />
        ))}
      </nav>
      <div className="sidebar-bottom">
        {!mobile && (
          <NavigationButton
            view="discovery"
            label="Settings"
            icon={Settings2}
            active={settings}
            collapsed={navCollapsed}
            onClick={() => navigate("discovery")}
          />
        )}
      </div>
    </aside>
  );
  const player = library.selected && (
    <Player library={library} playback={playback} navigate={navigatePlayback} />
  );
  const screen = (
    <>
      <RunBanner openActivity={() => navigate("activity")} />
      {listening ? (
        <TrackList
          library={library}
          reviewed={view === "reviewed"}
          onOpen={() => {
            if (mobile) setSheet(true);
          }}
          onPerson={(id) => selectPerson(id)}
        />
      ) : (
        <div id="workspace" data-view={view}>
          <Suspense fallback={<Loading />}>
            {view === "dig" ? (
              <Dig preset={preset} play={playHistory} />
            ) : view === "people" ? (
              <People
                personId={person}
                onProfile={selectPerson}
                onDig={openDig}
              />
            ) : view === "discovery" ? (
              <Discovery />
            ) : view === "connections" ? (
              <Connections />
            ) : view === "activity" ? (
              <Activity />
            ) : (
              <Shortcuts />
            )}
          </Suspense>
        </div>
      )}
    </>
  );
  const total = library.queue?.total ?? library.tracks.length;
  const content = (
    <div className="content-column">
      <main className={settings ? "settings-view" : ""}>
        <header className="page-header">
          <div>
            <h1 id="heading">{viewTitles[view]}</h1>
            {listening && (
              <p id="count" className="mt-1 text-sm text-muted-foreground">
                {total}{" "}
                {view === "reviewed"
                  ? `reviewed track${total === 1 ? "" : "s"}`
                  : `track${total === 1 ? "" : "s"} to discover`}
              </p>
            )}
            {view === "dig" && (
              <p className="mt-2 text-sm text-muted-foreground">
                Choose who to search. Find the records you’re missing.
              </p>
            )}
          </div>
        </header>
        {settings || listening ? (
          <Tabs value={view} onValueChange={(value) => navigate(value as View)}>
            <TabsList
              id={settings ? "settings-tabs" : "listening-tabs"}
              variant="line"
              aria-label={settings ? "Settings" : "Listening"}
            >
              {(settings
                ? [
                    ["discovery", "Discovery"],
                    ["connections", "Connections"],
                    ["activity", "Activity"],
                    ["shortcuts", "Shortcuts"],
                  ]
                : [
                    ["queue", "Current"],
                    ["reviewed", "Reviewed"],
                  ]
              ).map(([target, label]) => (
                <TabsTrigger key={target} value={target}>
                  {label}
                </TabsTrigger>
              ))}
            </TabsList>
            <TabsContent value={view}>{screen}</TabsContent>
          </Tabs>
        ) : (
          screen
        )}
      </main>
      {library.selected && (
        <footer className="player" hidden={mobile && sheet}>
          {!(mobile && sheet) && player}
        </footer>
      )}
    </div>
  );
  return (
    <div className="app-shell">
      <div className="topbar">
        <a
          href="?view=dig"
          className="brand"
          onClick={(event) => {
            event.preventDefault();
            openDig();
          }}
        >
          <AudioLines className="size-5 text-primary" />
          <span>Crate Digger</span>
        </a>
        <div className="flex items-center gap-2">
          {mobile && (
            <Button
              variant="ghost"
              id="mobile-settings"
              aria-label="Settings"
              onClick={() => navigate("discovery")}
            >
              <Settings2 />
              Settings
            </Button>
          )}
          <ThemeButton id="theme" />
        </div>
      </div>
      <audio
        ref={playback.audio}
        preload="none"
        onTimeUpdate={playback.sync}
        onDurationChange={playback.sync}
        onLoadedMetadata={playback.sync}
        onPlay={playback.sync}
        onPause={playback.sync}
        onEnded={playback.sync}
        onError={playback.failed}
      />
      {mobile ? (
        <div className="mobile-body">
          {content}
          {sidebar}
        </div>
      ) : (
        <ResizablePanelGroup
          orientation="horizontal"
          className="shell"
          defaultLayout={layout.defaultLayout}
          onLayoutChanged={layout.onLayoutChanged}
        >
          <ResizablePanel
            id="nav"
            panelRef={navRef}
            defaultSize={initialPanelSizes.current.nav}
            minSize={176}
            maxSize={360}
            collapsedSize={64}
            collapsible
            onResize={(size) => {
              const collapsed = size.inPixels < 100;
              setNavCollapsed(collapsed);
              writeStorage("crate-digger-nav-collapsed", String(collapsed));
            }}
          >
            {sidebar}
          </ResizablePanel>
          <ResizableHandle id="resize-nav" aria-label="Library width" />
          <ResizablePanel id="content" minSize={400}>
            {content}
          </ResizablePanel>
          {listening && (
            <>
              <ResizableHandle id="resize-detail" aria-label="Player width" />
              <ResizablePanel
                id="inspector-panel"
                panelRef={detailRef}
                defaultSize={initialPanelSizes.current.detail}
                minSize={256}
                maxSize={520}
                collapsible
                collapsedSize={48}
                onResize={(size) => {
                  const collapsed = size.inPixels < 100;
                  setDetailCollapsed(collapsed);
                  writeStorage(
                    "crate-digger-detail-collapsed",
                    String(collapsed),
                  );
                }}
              >
                <aside
                  id="inspector"
                  className={detailCollapsed ? "collapsed" : ""}
                >
                  <div className="inspector-heading">
                    <span className={detailCollapsed ? "sr-only" : ""}>
                      <Headphones className="mr-2 inline size-4" />
                      Now playing
                    </span>
                    <Button
                      id="toggle-detail"
                      variant="ghost"
                      size="icon"
                      aria-label={
                        detailCollapsed
                          ? "Expand player sidebar"
                          : "Collapse player sidebar"
                      }
                      aria-expanded={!detailCollapsed}
                      onClick={() =>
                        detailCollapsed
                          ? detailRef.current?.expand()
                          : detailRef.current?.collapse()
                      }
                    >
                      {detailCollapsed ? <ChevronLeft /> : <ChevronRight />}
                    </Button>
                  </div>
                  {!detailCollapsed && <Inspector library={library} />}
                </aside>
              </ResizablePanel>
            </>
          )}
        </ResizablePanelGroup>
      )}
      {mobile && (
        <Sheet open={sheet} onOpenChange={setSheet}>
          <SheetContent
            id="inspector"
            aria-modal="true"
            onOpenAutoFocus={(event) => {
              event.preventDefault();
              document.getElementById("close-detail")?.focus();
            }}
            side="bottom"
            className="h-[94dvh] rounded-t-2xl"
            showCloseButton={false}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              document
                .querySelector<HTMLButtonElement>(
                  `.track-select[data-track-id="${library.selected?.track_id}"]`,
                )
                ?.focus();
            }}
          >
            <div className="flex items-center justify-between border-b px-5 py-3">
              <SheetTitle>Now playing</SheetTitle>
              <ThemeButton />
              <Button
                id="close-detail"
                variant="ghost"
                onClick={() => setSheet(false)}
              >
                Back to tracks
              </Button>
            </div>
            <SheetDescription className="sr-only">
              Track details and playback controls
            </SheetDescription>
            <div
              id="sheet-detail"
              onTouchStart={(event) => {
                const p = event.changedTouches[0];
                swipeStart.current = { x: p.clientX, y: p.clientY };
              }}
              onTouchEnd={(event) => {
                const p = event.changedTouches[0],
                  start = swipeStart.current;
                swipeStart.current = null;
                if (!start || !library.selected) return;
                const x = p.clientX - start.x,
                  y = p.clientY - start.y;
                if (Math.abs(x) > 90 && Math.abs(x) > Math.abs(y) * 2)
                  void library.review(
                    library.selected,
                    x > 0 ? "up" : "dismiss",
                  );
              }}
              className="min-h-0 flex-1 overflow-y-auto px-5"
            >
              <Inspector library={library} />
            </div>
            <div id="sheet-embed" className="border-t p-4">
              {mobile && sheet && library.selected && (
                <Player
                  compact
                  library={library}
                  playback={playback}
                  navigate={navigatePlayback}
                />
              )}
            </div>
          </SheetContent>
        </Sheet>
      )}
    </div>
  );
}
function Application() {
  const { view, person, navigate } = useRoute();
  const [preset, setPreset] = useState<string[]>();
  const { resolvedTheme } = useTheme();
  useEffect(() => {
    document.documentElement.dataset.theme = resolvedTheme || "dark";
  }, [resolvedTheme]);
  const completed = useCallback(
    (run: Run) => {
      if (run.status === "done") {
        void queryClient.invalidateQueries({ queryKey: ["plan"] });
        void queryClient.invalidateQueries({ queryKey: ["integrations"] });
        if (run.kind === "sync" && run.result?.queue) navigate("queue");
      }
    },
    [navigate],
  );
  return (
    <RunsProvider onComplete={completed}>
      <Workspace
        view={view}
        person={person}
        navigate={navigate}
        preset={preset}
        setPreset={setPreset}
      />
      <Toaster closeButton position="bottom-right" />
    </RunsProvider>
  );
}
export default function App() {
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="dark"
      enableSystem={false}
      storageKey="crate-digger-theme"
    >
      <TooltipProvider>
        <Application />
      </TooltipProvider>
    </ThemeProvider>
  );
}

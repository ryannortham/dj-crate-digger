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
  ListMusic,
  Moon,
  Search,
  Pickaxe,
  Settings2,
  Sun,
  Users,
} from "lucide-react";
import {
  useDefaultLayout,
  useGroupRef,
  usePanelRef,
} from "react-resizable-panels";
import { ThemeProvider, useTheme } from "next-themes";
import { queryClient, readStorage, writeStorage } from "@/lib/api";
import { flushDrafts } from "@/lib/autosave";
import type { Run, Track, View } from "@/lib/types";
import { useMobile } from "@/hooks/use-mobile";
import { usePanelMotion } from "@/hooks/use-panel-motion";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  ScreenTransition,
  useScreenTransition,
} from "@/components/screen-transition";
import { Skeleton } from "@/components/ui/skeleton";
import { ScrollArea } from "@/components/ui/scroll-area";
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
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
const loadConnections = () =>
  import("@/features/connections").then((module) => ({
    default: module.Connections,
  }));
const loadDiscovery = () =>
  import("@/features/discovery").then((module) => ({
    default: module.Discovery,
  }));
const loadDig = () =>
  import("@/features/dig").then((module) => ({ default: module.Dig }));
const Connections = lazy(loadConnections);
const Discovery = lazy(loadDiscovery);
const Dig = lazy(loadDig);
const loadNames = () =>
  import("@/features/names").then((module) => ({ default: module.Names }));
const Names = lazy(loadNames);
function preloadView(view: View) {
  const load = {
    dig: loadDig,
    discovery: loadDiscovery,
    connections: loadConnections,
    names: loadNames,
  }[view as "dig" | "discovery" | "connections" | "names"];
  if (load) void load().catch(() => {});
}
import { People } from "@/features/people";
import { RunsProvider, useRuns } from "@/features/runs";
import { Activity } from "@/features/activity";
import { Inspector, TrackList, useLibrary } from "@/features/library";
import {
  Player,
  PlaybackProvider,
  adjacentPlayableTrack,
} from "@/features/playback";
import { Loading } from "@/components/shared";
import { WorkspaceHeader, WorkspacePanel } from "@/components/workspace-panel";

const settingsViews: View[] = [
  "discovery",
  "connections",
  "names",
  "activity",
  "shortcuts",
];
const viewTitles: Record<View, string> = {
  dig: "New Dig",
  queue: "Current",
  reviewed: "Reviewed",
  people: "Artists",
  discovery: "Discovery",
  connections: "Connections",
  names: "Artists",
  activity: "Activity",
  shortcuts: "Shortcuts",
};
const navigation = [
  ["dig", "New Dig", Pickaxe],
  ["queue", "Recommendations", ListMusic],
  ["people", "Artists", Users],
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
  const commitRoute = useScreenTransition(route, setRoute);
  useEffect(() => {
    let frame: number;
    const pop = () => {
      // React commits popstate updates eagerly, bypassing ViewTransition.
      // Leave that event before using the shared animated navigation path.
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => commitRoute(readRoute()));
    };
    window.addEventListener("popstate", pop);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("popstate", pop);
    };
  }, [commitRoute]);
  const navigate = useCallback(
    (view: View, person?: number) => {
      const current = readRoute();
      if (current.view === view && current.person === person) return;
      void flushDrafts();
      const params = new URLSearchParams({ view });
      if (person) params.set("person", String(person));
      history.pushState(
        { personOrigin: view === "people" && !!person },
        "",
        `?${params}`,
      );
      commitRoute({ view, person });
    },
    [commitRoute],
  );
  const backFromPerson = useCallback(() => {
    if (history.state?.personOrigin) {
      void flushDrafts();
      history.back();
    } else navigate("people");
  }, [navigate]);
  return { ...route, navigate, backFromPerson };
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
      variant={active ? "outline" : "ghost"}
      className={`nav-button ${active ? "active" : ""}`}
      onClick={onClick}
      onPointerEnter={() => preloadView(view)}
      onFocus={() => preloadView(view)}
    >
      <Icon className="size-4" />
      <span className="nav-label" aria-hidden="true">
        {label}
      </span>
    </Button>
  );
  return (
    <Tooltip>
      <TooltipTrigger asChild>{button}</TooltipTrigger>
      {collapsed && <TooltipContent side="right">{label}</TooltipContent>}
    </Tooltip>
  );
}
function Shortcuts() {
  return (
    <section className="settings-section">
      <h2>Keyboard shortcuts</h2>
      <h3>Playback</h3>
      <dl className="shortcut-list">
        <dt>
          <kbd>Space</kbd>
        </dt>
        <dd>Play / pause</dd>
      </dl>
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
  navigate: navigateRoute,
  backFromPerson,
  preset,
  setPreset,
}: {
  view: View;
  person?: number;
  navigate: (view: View, person?: number) => void;
  backFromPerson: () => void;
  preset?: string[];
  setPreset: (names?: string[]) => void;
}) {
  const mobile = useMobile(),
    library = useLibrary(view),
    runs = useRuns();
  const playbackLibrary = {
    ...library,
    selected: library.playbackTrack,
    tracks: library.playbackTracks,
    detail: library.playbackDetail,
  };
  const { prefetch } = library;
  const navigate = useCallback(
    (target: View, person?: number) => {
      prefetch(target);
      navigateRoute(target, person);
    },
    [navigateRoute, prefetch],
  );
  const [sheet, setSheet] = useState(false),
    [autoplay, setAutoplay] = useState(0);
  const [digSidebar, setDigSidebar] = useState<HTMLDivElement | null>(null);
  const [artistSearch, setArtistSearch] = useState("");
  const playerFooter = useRef<HTMLElement>(null);
  const observeMain = useCallback((main: HTMLElement | null) => {
    if (!main) return;
    const update = () => {
      playerFooter.current?.style.setProperty(
        "--workspace-scrollbar",
        `${main.offsetWidth - main.clientWidth}px`,
      );
    };
    const observer = new ResizeObserver(update);
    observer.observe(main);
    update();
    return () => observer.disconnect();
  }, []);
  const obscuredPlayerHeight = useRef<number | undefined>(undefined);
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
  const panels = usePanelMotion();
  const inspectorPanels = usePanelMotion();
  const inspectorGroup = useGroupRef();
  const inspectorWidth = useRef<number | undefined>(undefined);
  const inspectorPresent = useRef(false);
  useEffect(() => {
    writeStorage("crate-digger-nav-collapsed", String(navCollapsed));
  }, [navCollapsed]);
  useEffect(() => {
    writeStorage("crate-digger-detail-collapsed", String(detailCollapsed));
  }, [detailCollapsed]);
  const listening = view === "queue" || view === "reviewed",
    settings = settingsViews.includes(view);
  const hasInspector = listening || view === "dig";
  const previousLayout = useDefaultLayout({
    id: "crate-digger-panels",
    panelIds: hasInspector
      ? ["nav", "content", "inspector-panel"]
      : ["nav", "content"],
    storage: {
      getItem: (key) => readStorage(key) || null,
      setItem: writeStorage,
    },
  });
  // Keep the library in a stable group; adding the inspector must only resize content.
  const legacyLayout = useRef(previousLayout.defaultLayout).current;
  const storage = {
    getItem: (key: string) => readStorage(key) || null,
    setItem: writeStorage,
  };
  const layout = useDefaultLayout({
    id: "crate-digger-sidebar",
    panelIds: ["nav", "workspace-panel"],
    storage,
  });
  const inspectorLayout = useDefaultLayout({
    id: "crate-digger-inspector",
    panelIds: hasInspector ? ["content", "inspector-panel"] : ["content"],
    storage,
  });
  const initialLayout = legacyLayout && {
    nav: legacyLayout.nav,
    "workspace-panel": 100 - legacyLayout.nav,
  };
  const initialInspectorLayout = legacyLayout?.["inspector-panel"] !==
    undefined && {
    content: (100 * legacyLayout.content) / (100 - legacyLayout.nav),
    "inspector-panel":
      (100 * legacyLayout["inspector-panel"]) / (100 - legacyLayout.nav),
  };
  const swipeStart = useRef<{ x: number; y: number } | null>(null);
  const navigatePlayback = (direction: -1 | 1) => {
    const track = adjacentPlayableTrack(
      library.playbackTracks,
      library.playbackTrack?.track_id,
      direction,
    );
    if (track) {
      if (library.playingRelated)
        library.playRelated(track, library.playbackTracks);
      else library.playTrack(track.track_id);
      setAutoplay((value) => value + 1);
    }
  };
  const playHistory = (track: Track, items: Track[]) => {
    library.playHistory(track, items);
    setAutoplay((value) => value + 1);
  };
  const playRelated = (track: Track, items: Track[]) => {
    library.playRelated(track, items);
    setAutoplay((value) => value + 1);
  };
  const openDig = (names?: string[]) => {
    setPreset(names);
    navigate("dig");
  };
  const selectPerson = (id?: number) => {
    if (id === undefined) backFromPerson();
    else navigate("people", id);
  };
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
      ["sync", "digs-start"].includes(runs.run.kind) &&
      refreshedRun.current !== runs.run.id
    ) {
      refreshedRun.current = runs.run.id;
      void load();
    }
  }, [load, runs.run]);
  const brand = (
    <a
      href="?view=dig"
      className="brand"
      aria-label="Crate Digger"
      onClick={(event) => {
        event.preventDefault();
        openDig();
      }}
    >
      <AudioLines className="brand-logo size-5 text-primary" />
      <span className="nav-label">Crate Digger</span>
    </a>
  );
  const sidebar = (
    <aside className={`sidebar ${navCollapsed && !mobile ? "collapsed" : ""}`}>
      <div className="sidebar-heading">
        {!mobile && brand}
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
            onClick={() => panels.toggle(navRef.current, detailRef.current)}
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
          <>
            <NavigationButton
              view="discovery"
              label="Settings"
              icon={Settings2}
              active={settings}
              collapsed={navCollapsed}
              onClick={() => navigate("discovery")}
            />
            <ThemeButton id="theme" />
          </>
        )}
      </div>
    </aside>
  );
  const player = playbackLibrary.selected && (
    <Player library={playbackLibrary} navigate={navigatePlayback} />
  );
  const screen = (
    <div key={view} className="screen-content">
      {listening ? (
        <TrackList
          library={library}
          reviewed={view === "reviewed"}
          onPlay={(id) => {
            library.playTrack(id);
            setAutoplay((value) => value + 1);
          }}
          onOpen={() => {
            if (mobile) {
              obscuredPlayerHeight.current =
                playerFooter.current?.getBoundingClientRect().height;
              setSheet(true);
            }
          }}
          onPerson={(id) => selectPerson(id)}
        />
      ) : (
        <div id="workspace" data-view={view}>
          <Suspense fallback={<Loading />}>
            {view === "dig" ? (
              <Dig
                sidebarTarget={digSidebar}
                inlineControls={mobile}
                openActivity={() => navigate("activity")}
                preset={preset}
                play={playHistory}
                onPerson={selectPerson}
                onHistorySelect={() => {
                  if (detailRef.current?.isCollapsed())
                    inspectorPanels.toggle(detailRef.current);
                }}
                onPresetConsumed={() => setPreset(undefined)}
              />
            ) : view === "people" ? (
              <People
                library={library}
                searchText={artistSearch}
                personId={person}
                onProfile={selectPerson}
                play={playHistory}
              />
            ) : view === "discovery" ? (
              <Discovery />
            ) : view === "connections" ? (
              <Connections />
            ) : view === "names" ? (
              <Names />
            ) : view === "activity" ? (
              <Activity />
            ) : (
              <Shortcuts />
            )}
          </Suspense>
        </div>
      )}
    </div>
  );
  const tabViews: View[] = settings ? settingsViews : ["queue", "reviewed"];
  const tabOptions = tabViews.map(
    (target) => [target, viewTitles[target]] as const,
  );
  const playerPanel = (
    <div
      className="player-slot"
      data-open={
        !!playbackLibrary.selected ||
        (listening && library.listPending && !library.error)
      }
    >
      <div className="player-clip">
        <footer
          ref={playerFooter}
          style={
            mobile && sheet
              ? { height: obscuredPlayerHeight.current }
              : undefined
          }
          className={`player ${mobile && sheet ? "player-obscured" : ""}`}
          inert={!playbackLibrary.selected || (mobile && sheet)}
        >
          {!(mobile && sheet) &&
            (player ||
              (listening && library.listPending && !library.error && (
                <div className="player-content" aria-hidden="true">
                  <div className="player-identity">
                    <span className="player-provider-placeholder" />
                    <div className="playing">
                      <strong>
                        <Skeleton className="h-[1lh] w-32 max-w-full" />
                      </strong>
                      <span className="player-artist">
                        <Skeleton className="h-[1lh] w-20 max-w-full" />
                      </span>
                    </div>
                  </div>
                  <div className="player-centre" />
                  <div className="player-tools">
                    <div className="review-actions flex shrink-0 gap-1">
                      {[0, 1, 2].map((action) => (
                        <Skeleton key={action} className="size-8" />
                      ))}
                    </div>
                  </div>
                </div>
              )))}
        </footer>
      </div>
    </div>
  );
  const pageHeader = (
    <header
      className={`page-header ${settings ? "settings-header" : listening || view === "people" ? "listening-header" : ""}`}
      hidden={view === "dig" || (view === "people" && !!person)}
    >
      <div className="page-heading">
        {view !== "dig" && <h1 id="heading">{viewTitles[view]}</h1>}
      </div>
      {(listening || view === "people") && (
        <div className="dig-history-search">
          <Search className="size-4 text-muted-foreground" aria-hidden="true" />
          <Input
            type="search"
            aria-label={view === "people" ? "Search artists" : "Search tracks"}
            placeholder={
              view === "people" ? "Search artists…" : "Search tracks…"
            }
            value={view === "people" ? artistSearch : library.searchText}
            onChange={(event) =>
              view === "people"
                ? setArtistSearch(event.target.value)
                : library.setSearchText(event.target.value)
            }
          />
        </div>
      )}
      {(settings || listening) && (
        <TabsList
          id={settings ? "settings-tabs" : "listening-tabs"}
          aria-label={settings ? "Settings" : "Listening"}
        >
          {tabOptions.map(([target, label]) => (
            <TabsTrigger
              key={target}
              value={target}
              onPointerEnter={() => {
                preloadView(target as View);
                prefetch(target as View);
              }}
              onFocus={(event) => {
                preloadView(target as View);
                prefetch(target as View);
                event.currentTarget.scrollIntoView({
                  block: "nearest",
                  inline: "nearest",
                });
              }}
            >
              {label}
            </TabsTrigger>
          ))}
        </TabsList>
      )}
    </header>
  );
  const main = (
    <main
      ref={observeMain}
      className={
        settings
          ? "settings-view"
          : view === "people" && person
            ? "person-view"
            : ""
      }
    >
      {settings || listening ? (
        <Tabs
          value={view}
          onValueChange={(value) => navigate(value as View)}
          className="page-tabs"
        >
          <WorkspaceHeader>{pageHeader}</WorkspaceHeader>
          <TabsContent value={view}>{screen}</TabsContent>
          {tabOptions
            .filter(([target]) => target !== view)
            .map(([target]) => (
              <TabsContent key={target} value={target} />
            ))}
        </Tabs>
      ) : (
        <>
          {view === "people" && !person ? (
            <WorkspaceHeader>{pageHeader}</WorkspaceHeader>
          ) : (
            pageHeader
          )}
          {screen}
        </>
      )}
    </main>
  );
  const workspace = <WorkspacePanel>{main}</WorkspacePanel>;
  const content = (
    <div className="content-column">
      {mobile ? <ScreenTransition>{workspace}</ScreenTransition> : workspace}
      {playerPanel}
    </div>
  );
  return (
    <PlaybackProvider
      track={library.playbackTrack}
      autoplay={autoplay}
      onEnded={() => navigatePlayback(1)}
    >
      <div className="app-shell">
        {mobile && (
          <div className="topbar">
            {brand}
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
        )}
        {mobile ? (
          <div className="mobile-body">
            {content}
            {sidebar}
          </div>
        ) : (
          <div className="desktop-body">
            <ResizablePanelGroup
              elementRef={panels.group}
              orientation="horizontal"
              className="shell"
              defaultLayout={layout.defaultLayout ?? initialLayout}
              onLayoutChanged={layout.onLayoutChanged}
              onPointerDownCapture={(event) => {
                if (
                  (event.target as HTMLElement).closest(
                    '[data-slot="resizable-handle"]',
                  )
                )
                  panels.stop();
              }}
              onKeyDownCapture={(event) => {
                if (
                  (event.target as HTMLElement).closest(
                    '[data-slot="resizable-handle"]',
                  )
                )
                  panels.stop();
              }}
            >
              <ResizablePanel
                id="nav"
                panelRef={navRef}
                groupResizeBehavior="preserve-pixel-size"
                defaultSize={initialPanelSizes.current.nav}
                minSize={208}
                maxSize={360}
                collapsedSize={64}
                collapsible
                onResize={(size) => {
                  const collapsed = size.inPixels < 100;
                  setNavCollapsed(collapsed);
                }}
              >
                {sidebar}
              </ResizablePanel>
              <ResizableHandle id="resize-nav" aria-label="Library width" />
              <ResizablePanel id="workspace-panel" minSize={664}>
                <ScreenTransition>
                  <ResizablePanelGroup
                    id="workspace-layout"
                    groupRef={inspectorGroup}
                    elementRef={inspectorPanels.group}
                    className="workspace-panels"
                    orientation="horizontal"
                    defaultLayout={
                      inspectorLayout.defaultLayout ??
                      (hasInspector && initialInspectorLayout
                        ? initialInspectorLayout
                        : undefined)
                    }
                    onLayoutChange={() => {
                      // Dragging must hide contents before the pointer is released.
                      const panel = detailRef.current;
                      if (panel) setDetailCollapsed(panel.isCollapsed());
                    }}
                    onLayoutChanged={(value, meta) => {
                      const present = "inspector-panel" in value;
                      const restoring = present && !inspectorPresent.current;
                      inspectorPresent.current = present;
                      if (
                        restoring &&
                        inspectorWidth.current !== undefined &&
                        inspectorPanels.group.current
                      ) {
                        const width =
                          inspectorPanels.group.current.clientWidth -
                          (document
                            .getElementById("resize-detail")
                            ?.getBoundingClientRect().width ?? 0);
                        const percentage =
                          (inspectorWidth.current / width) * 100;
                        inspectorGroup.current?.setLayout({
                          content: 100 - percentage,
                          "inspector-panel": percentage,
                        });
                        return;
                      }
                      if (present && inspectorPanels.group.current) {
                        // Remember the committed layout before navigation can unmount
                        // the panel. ResizeObserver may not have delivered its pixels yet.
                        const width =
                          inspectorPanels.group.current.clientWidth -
                          (document
                            .getElementById("resize-detail")
                            ?.getBoundingClientRect().width ?? 0);
                        inspectorWidth.current =
                          (width * value["inspector-panel"]) / 100;
                        setDetailCollapsed(inspectorWidth.current < 100);
                      }
                      inspectorLayout.onLayoutChanged(value, {
                        ...meta,
                        requestedLayout: undefined,
                      });
                    }}
                    onPointerDownCapture={inspectorPanels.stop}
                    onKeyDownCapture={inspectorPanels.stop}
                  >
                    <ResizablePanel id="content" minSize={400}>
                      {content}
                    </ResizablePanel>
                    {hasInspector && (
                      <>
                        <ResizableHandle
                          id="resize-detail"
                          aria-label={
                            view === "dig" ? "Dig panel width" : "Player width"
                          }
                        />
                        <ResizablePanel
                          id="inspector-panel"
                          panelRef={detailRef}
                          groupResizeBehavior="preserve-pixel-size"
                          defaultSize={initialPanelSizes.current.detail}
                          minSize={256}
                          maxSize={520}
                          collapsible
                          collapsedSize={48}
                        >
                          <aside
                            id="inspector"
                            className={detailCollapsed ? "collapsed" : ""}
                          >
                            <div className="inspector-heading">
                              <Button
                                id="toggle-detail"
                                variant="ghost"
                                size="icon"
                                aria-label={
                                  detailCollapsed
                                    ? view === "dig"
                                      ? "Expand dig sidebar"
                                      : "Expand player sidebar"
                                    : view === "dig"
                                      ? "Collapse dig sidebar"
                                      : "Collapse player sidebar"
                                }
                                aria-expanded={!detailCollapsed}
                                onClick={() =>
                                  inspectorPanels.toggle(detailRef.current)
                                }
                              >
                                {detailCollapsed ? (
                                  <ChevronLeft />
                                ) : (
                                  <ChevronRight />
                                )}
                              </Button>
                            </div>
                            <ScrollArea
                              className="inspector-scroll min-h-0 flex-1"
                              viewportClassName="inspector-body"
                              inert={detailCollapsed}
                              aria-hidden={detailCollapsed}
                            >
                              {view === "dig" ? (
                                <div
                                  ref={setDigSidebar}
                                  className="dig-panel-slot"
                                />
                              ) : (
                                <Inspector
                                  library={library}
                                  onPerson={selectPerson}
                                  play={playRelated}
                                />
                              )}
                            </ScrollArea>
                          </aside>
                        </ResizablePanel>
                      </>
                    )}
                  </ResizablePanelGroup>
                </ScreenTransition>
              </ResizablePanel>
            </ResizablePanelGroup>
          </div>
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
              <ScrollArea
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
                className="min-h-0 flex-1"
                viewportClassName="px-5"
              >
                <Inspector
                  library={library}
                  onPerson={selectPerson}
                  play={playRelated}
                />
              </ScrollArea>
              <div id="sheet-embed" className="border-t p-4">
                {mobile && sheet && playbackLibrary.selected && (
                  <Player
                    compact
                    library={playbackLibrary}
                    navigate={navigatePlayback}
                  />
                )}
              </div>
            </SheetContent>
          </Sheet>
        )}
      </div>
    </PlaybackProvider>
  );
}
function Application() {
  const { view, person, navigate, backFromPerson } = useRoute();
  const [preset, setPreset] = useState<string[]>();
  const { resolvedTheme } = useTheme();
  useEffect(() => {
    document.documentElement.dataset.theme = resolvedTheme || "dark";
  }, [resolvedTheme]);
  const completed = useCallback(
    (run: Run) => {
      if (run.result?.queue)
        void queryClient.invalidateQueries({ queryKey: ["library"] });
      if (run.status === "done") {
        void queryClient.invalidateQueries({ queryKey: ["plan"] });
        void queryClient.invalidateQueries({ queryKey: ["integrations"] });
        void queryClient.invalidateQueries({ queryKey: ["library"] });
        void queryClient.invalidateQueries({ queryKey: ["dig"] });
        void queryClient.invalidateQueries({ queryKey: ["search-history"] });
        if (run.kind === "assessments-retry" && run.result?.queue)
          navigate("queue");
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
        backFromPerson={backFromPerson}
        preset={preset}
        setPreset={setPreset}
      />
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

import { BrandMark } from "@/components/brand-mark";
import { filterControlsDisabled } from "@/lib/filters";
import { SetupPrompt, useSetup } from "@/components/setup";
import {
  readLibraryLocation,
  saveLibraryLocation,
} from "@/lib/library-location";
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  Download,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ListMusic,
  Palette,
  Search,
  Pickaxe,
  Settings,
  Users,
} from "lucide-react";
import {
  useDefaultLayout,
  useGroupRef,
  usePanelRef,
} from "react-resizable-panels";
import { ThemeProvider, useTheme } from "next-themes";
import { RadioGroup as RadioGroupPrimitive } from "radix-ui";
import { ButtonGroup } from "@/components/ui/button-group";
import { AppearancePreview } from "@/components/appearance-preview";
import {
  HighlightProvider,
  highlights,
  useHighlight,
} from "@/components/highlight-provider";
import { queryClient, readStorage, writeStorage } from "@/lib/api";
import { flushDrafts } from "@/lib/autosave";
import type { Run, Track, View } from "@/lib/types";
import { useMobile } from "@/hooks/use-mobile";
import { usePanelMotion } from "@/hooks/use-panel-motion";
import { useFilterWorkflow } from "@/hooks/use-filter-workflow";
import { Button } from "@/components/ui/button";
import { Collapsible } from "@/components/ui/collapsible";
import { FilterPanel } from "@/components/filters";
import { TrackFilterSearch, TrackFilters } from "@/features/track-filters";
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
const pageLoaders = {
  connections: () =>
    import("@/features/connections").then((module) => ({
      default: module.Connections,
    })),
  discovery: () =>
    import("@/features/discovery").then((module) => ({
      default: module.Discovery,
    })),
  dig: () =>
    import("@/features/dig").then((module) => ({ default: module.Dig })),
  grouping: () =>
    import("@/features/grouping").then((module) => ({
      default: module.Grouping,
    })),
  activity: () =>
    import("@/features/activity").then((module) => ({
      default: module.Activity,
    })),
  people: () =>
    import("@/features/people").then((module) => ({ default: module.People })),
  downloads: () =>
    import("@/features/downloads").then((module) => ({
      default: module.Downloads,
    })),
  security: () =>
    import("@/features/security").then((module) => ({
      default: module.Security,
    })),
};
const Connections = lazy(pageLoaders.connections);
const Discovery = lazy(pageLoaders.discovery);
const Dig = lazy(pageLoaders.dig);
const Grouping = lazy(pageLoaders.grouping);
const Activity = lazy(pageLoaders.activity);
const People = lazy(pageLoaders.people);
const Downloads = lazy(pageLoaders.downloads);
const Security = lazy(pageLoaders.security);
function preloadView(view: View) {
  if (view === "queue" || view === "reviewed") return;
  void pageLoaders[view]().catch(() => {});
}
import {
  DownloadsProvider,
  DownloadsToast,
  useDownloads,
  activeDownload,
  attentionDownload,
} from "@/features/downloads-state";
import {
  ArtistDirectorySearch,
  ArtistFilters,
  useArtistFilters,
} from "@/features/artist-filters";
import { RunsProvider, useRuns } from "@/features/runs";
import { DigProgressToast } from "@/features/dig-progress-toast";
import { Inspector, TrackList, useLibrary } from "@/features/library";
import {
  Player,
  PlaybackProvider,
  isPlayable,
  adjacentPlayableTrack,
} from "@/features/playback";
import { Loading } from "@/components/shared";
import { ErrorBoundary } from "@/components/error-boundary";
import {
  CompactSettings,
  CompactShortcuts,
  CompactTabLabel,
} from "@/features/compact-settings";
import { useMedia } from "@/hooks/use-media";
import { usePhoneNavigation } from "@/hooks/use-phone-navigation";
import {
  WorkspaceHeader,
  WorkspacePanel,
  MobileSettingsButton,
} from "@/components/workspace-panel";

const tabletQuery =
  "(min-width: 851px) and (max-width: 1100px) and (pointer: coarse)";
const settingsViews: View[] = [
  "discovery",
  "connections",
  "grouping",
  "security",
  "activity",
];
const viewTitles: Record<View, string> = {
  security: "Security",
  downloads: "Downloads",
  dig: "New Dig",
  queue: "New",
  reviewed: "Reviewed",
  people: "Artists",
  discovery: "General",
  connections: "Connections",
  grouping: "Grouping",
  activity: "Activity",
};
const navigation = [
  ["dig", "New Dig", Pickaxe],
  ["queue", "Listen", ListMusic],
  ["people", "Artists", Users],
  ["downloads", "Downloads", Download],
] as const;
function readRoute() {
  const params = new URLSearchParams(location.search);
  const requested = params.get("view");
  const retiredSettingsView =
    requested === "tuning" || requested === "shortcuts";
  const view = retiredSettingsView ? "discovery" : requested;
  if (retiredSettingsView) {
    params.set("view", "discovery");
    history.replaceState(null, "", `?${params}`);
  }
  return {
    view:
      view && view in viewTitles
        ? (view as View)
        : window.matchMedia("(max-width: 850px)").matches
          ? ("queue" as const)
          : ("dig" as const),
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
    const state = history.state as { personOrigin?: boolean } | null;
    if (state?.personOrigin) {
      void flushDrafts();
      history.back();
    } else navigate("people");
  }, [navigate]);
  return { ...route, navigate, backFromPerson };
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
      className={`nav-button ${active ? "active bg-control-selected not-disabled:not-aria-disabled:hover:bg-control-selected-hover dark:bg-control-selected dark:not-disabled:not-aria-disabled:hover:bg-control-selected-hover dark:focus-visible:border-ring" : ""}`}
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
function Appearance() {
  const { theme, setTheme } = useTheme();
  const { highlight, setHighlight } = useHighlight();
  return (
    <section className="space-y-7" aria-labelledby="appearance-heading">
      <h2 id="appearance-heading" className="text-lg font-semibold">
        Appearance
      </h2>
      <RadioGroupPrimitive.Root
        asChild
        orientation="horizontal"
        aria-labelledby="appearance-heading"
        value={theme ?? "dark"}
        onValueChange={setTheme}
      >
        <ButtonGroup
          role="radiogroup"
          className="setting-choices appearance-choices"
        >
          {(["dark", "light", "system"] as const).map((value) => (
            <RadioGroupPrimitive.Item key={value} value={value} asChild>
              <Button
                variant="outline"
                className="setting-choice appearance-choice"
              >
                <AppearancePreview mode={value} />
                <span>{value[0].toUpperCase() + value.slice(1)}</span>
              </Button>
            </RadioGroupPrimitive.Item>
          ))}
        </ButtonGroup>
      </RadioGroupPrimitive.Root>
      <div className="space-y-3">
        <RadioGroupPrimitive.Root
          asChild
          orientation="horizontal"
          aria-label="Highlight colour"
          value={highlight}
          onValueChange={(value) => {
            const selected = highlights.find((item) => item === value);
            if (selected) setHighlight(selected);
          }}
        >
          <ButtonGroup
            role="radiogroup"
            className="setting-choices highlight-choices"
          >
            {highlights.map((value) => (
              <RadioGroupPrimitive.Item key={value} value={value} asChild>
                <Button
                  variant="outline"
                  className="setting-choice highlight-choice"
                >
                  <Palette
                    aria-hidden="true"
                    className={`highlight-icon highlight-${value}`}
                  />
                  <span>{value[0].toUpperCase() + value.slice(1)}</span>
                </Button>
              </RadioGroupPrimitive.Item>
            ))}
          </ButtonGroup>
        </RadioGroupPrimitive.Root>
      </div>
    </section>
  );
}
function Shortcuts() {
  return (
    <section className="space-y-7" aria-labelledby="shortcuts-heading">
      <h2 id="shortcuts-heading" className="text-lg font-semibold">
        Keyboard shortcuts
      </h2>
      <dl className="shortcut-list">
        <dt>
          <kbd>Space</kbd>
        </dt>
        <dd>Play / pause</dd>
        <dt>
          <kbd>↑</kbd> <kbd>↓</kbd>
        </dt>
        <dd>Select track</dd>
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
  const downloads = useDownloads();
  const setup = useSetup(view === "dig" || view === "connections");
  const [setupSkipped, setSetupSkipped] = useState(
    () => readStorage("setup-skipped") === "true",
  );
  const mobile = useMobile(),
    library = useLibrary(view),
    runs = useRuns();
  useEffect(() => {
    if (view === "downloads" && downloads.loaded && !downloads.enabled)
      navigateRoute("connections");
  }, [view, downloads.enabled, downloads.loaded, navigateRoute]);
  const playbackLibrary = {
    ...library,
    selected: library.playbackTrack,
    tracks: library.playbackTracks,
    detail: library.playbackDetail,
  };
  const { prefetch } = library;
  const trackFiltersDisabled = filterControlsDisabled(
    library.queue?.total,
    library.filters,
    library.listPending,
  );
  const navigate = useCallback(
    (target: View, person?: number) => {
      prefetch(target);
      navigateRoute(target, person);
    },
    [navigateRoute, prefetch],
  );
  const [sheet, setSheetState] = useState(
      () => !!readLibraryLocation(view).sheetOpen,
    ),
    [autoplay, setAutoplay] = useState(0);
  const [inspectSelection, setInspectSelection] = useState(
    () => !!readLibraryLocation(view).inspectSelection,
  );
  const [detailsOpen, setDetailsOpen] = useState(false);
  const detailsToggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (detailsOpen) detailsToggle.current?.scrollIntoView({ block: "start" });
  }, [detailsOpen]);
  const returnFocus = useRef<HTMLElement | null>(null);
  function setSheet(value: boolean, inspect = false) {
    if (value) {
      returnFocus.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      obscuredPlayerHeight.current =
        playerFooter.current?.getBoundingClientRect().height;
      setInspectSelection(inspect);
      setDetailsOpen(false);
    }
    setSheetState(value);
    if (view === "queue" || view === "reviewed")
      saveLibraryLocation(view, {
        sheetOpen: value,
        inspectSelection: inspect,
      });
  }
  const [digSidebar, setDigSidebar] = useState<HTMLDivElement | null>(null);
  const [artistFilters] = useArtistFilters();
  const {
    enabled: artistFiltersOpen,
    setEnabled: setArtistFiltersOpen,
    appliedFilters: appliedArtistFilters,
  } = useFilterWorkflow(artistFilters);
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
  const tablet = useMedia(tabletQuery);
  const mobileBody = usePhoneNavigation(view, person);
  const [navCollapsed, setNavCollapsed] = useState(
      readStorage("crate-digger-nav-collapsed") === "true",
    ),
    [detailCollapsed, setDetailCollapsed] = useState(
      readStorage("crate-digger-detail-collapsed") === "true",
    );
  const initialPanelSizes = useRef(panelSizes(navCollapsed, detailCollapsed));
  const navRef = usePanelRef(),
    detailRef = usePanelRef();
  const panels = usePanelMotion();
  const inspectorPanels = usePanelMotion();
  const inspectorGroup = useGroupRef();
  const inspectorWidth = useRef<number | undefined>(undefined);
  const inspectorPresent = useRef(false);
  // Keep the last wide layout independent of temporary tablet constraints.
  const wideSizes = useRef({ ...initialPanelSizes.current });
  const adapting = useRef(false);
  useEffect(() => {
    if (mobile) return;
    if (tablet) {
      adapting.current = true;
      navRef.current?.collapse();
      if (wideSizes.current.detail >= 100) detailRef.current?.resize(288);
    } else if (adapting.current) {
      navRef.current?.resize(wideSizes.current.nav);
      detailRef.current?.resize(wideSizes.current.detail);
      adapting.current = false;
    }
  }, [tablet, mobile, navRef, detailRef]);
  useEffect(() => {
    if (!tablet && !mobile) {
      writeStorage("crate-digger-nav-collapsed", String(navCollapsed));
      writeStorage("crate-digger-detail-collapsed", String(detailCollapsed));
    }
  }, [navCollapsed, detailCollapsed, tablet, mobile]);
  const listening = view === "queue" || view === "reviewed",
    settings = settingsViews.includes(view);
  const [sidePanelHidden, setSidePanelHidden] = useState(false);
  function showInspector() {
    if (listening) {
      return (
        !!library.selected ||
        !!library.tracks.length ||
        (library.listPending && !library.error)
      );
    }
    if (view === "dig")
      return !sidePanelHidden && (setupSkipped || !setup.data?.setup?.needed);
    return view === "downloads" && !sidePanelHidden;
  }
  const hasInspector = showInspector();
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
  function migratePanelLayout() {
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
    return { initialLayout, initialInspectorLayout };
  }
  const { initialLayout, initialInspectorLayout } = migratePanelLayout();
  const selectPlaybackTrack = (track: Track) => {
    const tracks = library.playbackTracks;
    const present = tracks.some((item) => item.track_id === track.track_id);
    if (library.playingRelated || !present)
      library.playRelated(track, present ? tracks : [track, ...tracks]);
    else library.playTrack(track.track_id);
    setAutoplay((value) => value + 1);
  };
  const navigatePlayback = (direction: -1 | 1) => {
    const track = adjacentPlayableTrack(
      library.playbackTracks,
      library.playbackTrack?.track_id,
      direction,
      library.playbackIncludesReviewed,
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
  const sheetRoute = useRef({ mobile, view });
  useEffect(() => {
    if (
      sheetRoute.current.mobile === mobile &&
      sheetRoute.current.view === view
    )
      return;
    sheetRoute.current = { mobile, view };
    setSheetState(false);
    if (view === "queue" || view === "reviewed")
      saveLibraryLocation(view, { sheetOpen: false });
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
          '[role="dialog"]:not([data-slot="sheet-content"]):not([data-slot="toast"]):not([data-slot="play-queue"]),[role="alertdialog"]:not([data-slot="toast"])',
        )
      )
        return;
      if (!listening) return;
      if (
        sheet &&
        !inspectSelection &&
        !document.querySelector('[data-slot="play-queue"]')
      )
        return;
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
    // Drawer primitives stop arrow-key bubbling; handle listening shortcuts in capture.
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [library, listening, sheet, inspectSelection]);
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
  const renderBrand = () => (
    <a
      href="?view=dig"
      className="brand"
      aria-label="Crate Digger"
      onClick={(event) => {
        event.preventDefault();
        openDig();
      }}
    >
      <BrandMark className="brand-logo size-5 text-primary" />
      <span className="nav-label">Crate Digger</span>
    </a>
  );
  const brand = renderBrand();
  const renderNavigation = () => (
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
        {navigation
          .filter(([target]) => target !== "downloads" || downloads.enabled)
          .map(([target, label, Icon]) => (
            <NavigationButton
              key={target}
              id={target === "dig" ? "sync" : undefined}
              view={target}
              label={
                target === "downloads" &&
                downloads.jobs.some(
                  (j) => activeDownload(j) || attentionDownload(j),
                )
                  ? `Downloads (${downloads.jobs.filter(activeDownload).length || "!"})`
                  : label
              }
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
              icon={Settings}
              active={settings}
              collapsed={navCollapsed}
              onClick={() => navigate("discovery")}
            />
          </>
        )}
      </div>
    </aside>
  );
  const sidebar = renderNavigation();
  const openPlayingTrack = (track: Track) => {
    const current = library.playbackDetail.data;
    const target = (
      current?.track_id === track.track_id ? current.verdict : track.verdict
    )
      ? "reviewed"
      : "queue";
    library.revealTrack(track, target);
    setSheet(false);
    navigate(target);
  };
  const player = playbackLibrary.selected && (
    <Player
      mini={mobile}
      onTrack={mobile ? () => setSheet(true) : openPlayingTrack}
      onQueueSelect={selectPlaybackTrack}
      library={playbackLibrary}
      navigate={navigatePlayback}
      onPerson={selectPerson}
    />
  );
  const settingsContent = {
    security: <Security />,
    connections: <Connections />,
    grouping: <Grouping />,
  }[view as "security" | "connections" | "grouping"];
  const renderScreen = () => (
    <div key={view} className="screen-content">
      {listening ? (
        <TrackList
          library={library}
          reviewed={view === "reviewed"}
          onPlay={(id) => {
            library.playTrack(id);
            setAutoplay((value) => value + 1);
          }}
          onStartDig={openDig}
          onOpen={(track, details) => {
            if (mobile && !details && isPlayable(track)) {
              library.playTrack(track.track_id);
              setAutoplay((value) => value + 1);
            } else if (mobile) {
              setSheet(true, true);
            }
          }}
          onPerson={(id) => selectPerson(id)}
        />
      ) : (
        <div id="workspace" data-view={view}>
          <Suspense
            fallback={
              <Loading text="Loading page…">
                <div className="space-y-7">
                  {[0, 1, 2].map((section) => (
                    <div className="space-y-4" key={section}>
                      <Skeleton className="h-6 w-40" />
                      <Skeleton className="h-9 w-full max-w-xl" />
                      <Skeleton className="h-9 w-full max-w-xl" />
                    </div>
                  ))}
                </div>
              </Loading>
            }
          >
            {view === "dig" &&
            (setup.isPending ||
              (setup.isFetching &&
                setup.data?.setup?.needed &&
                !setupSkipped)) ? (
              <Loading text="Checking your setup…" />
            ) : view === "dig" && setup.data?.setup?.needed && !setupSkipped ? (
              <SetupPrompt
                onConnections={() => navigate("connections")}
                onSkip={() => {
                  writeStorage("setup-skipped", "true");
                  setSetupSkipped(true);
                }}
              />
            ) : view === "dig" ? (
              <Dig
                onPanelHidden={setSidePanelHidden}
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
            ) : view === "downloads" ? (
              <Downloads
                onPanelHidden={setSidePanelHidden}
                onConnections={() => navigate("connections")}
                onPerson={selectPerson}
                select={library.playHistory}
                sidebarTarget={digSidebar}
                mobile={mobile}
                play={playHistory}
              />
            ) : view === "people" ? (
              <People
                filters={appliedArtistFilters}
                library={library}
                personId={person}
                onProfile={selectPerson}
                play={playHistory}
              />
            ) : view === "discovery" ? (
              <div className="space-y-10">
                <Appearance />
                <Discovery />
                <CompactShortcuts>
                  <Shortcuts />
                </CompactShortcuts>
              </div>
            ) : (
              (settingsContent ?? (
                <Activity onConnections={() => navigate("connections")} />
              ))
            )}
          </Suspense>
        </div>
      )}
    </div>
  );
  const screen = (
    <ErrorBoundary scope="this page" resetKey={`${view}:${person}`}>
      {renderScreen()}
    </ErrorBoundary>
  );
  const tabViews: View[] = settings ? settingsViews : ["queue", "reviewed"];
  const tabOptions = tabViews.map(
    (target) => [target, viewTitles[target]] as const,
  );
  const playerLoading = listening && library.listPending && !library.error;
  const renderPlayer = () => (
    <div
      className="player-slot"
      data-open={!!playbackLibrary.selected || playerLoading}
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
              (mobile && playerLoading ? (
                <div className="mobile-mini" aria-hidden="true">
                  <div className="mini-identity">
                    <Skeleton className="player-cover size-11 shrink-0 rounded-md" />
                    <span className="mini-text space-y-1">
                      <Skeleton className="h-4 w-32 max-w-full" />
                      <Skeleton className="h-3 w-20 max-w-full" />
                    </span>
                  </div>
                  <Skeleton className="size-11 rounded-full" />
                </div>
              ) : null) ||
              (playerLoading && (
                <div className="player-content" aria-hidden="true">
                  <div className="player-identity">
                    <span className="player-provider-placeholder" />
                    <Skeleton className="player-cover size-11 shrink-0 rounded-[7px]" />
                    <div className="playing">
                      <strong>
                        <Skeleton className="h-[1lh] w-32 max-w-full" />
                      </strong>
                      <span className="player-artist">
                        <Skeleton className="h-[1lh] w-20 max-w-full" />
                      </span>
                    </div>
                  </div>
                  <div className="player-centre">
                    <div className="audio-player">
                      <div className="transport flex flex-wrap items-center justify-center gap-2">
                        {[0, 1, 2].map((control) => (
                          <Skeleton
                            key={control}
                            className={
                              control === 1
                                ? "size-9 rounded-full"
                                : "transport-secondary size-8 rounded-full"
                            }
                          />
                        ))}
                      </div>
                      <div className="playback-progress flex items-center gap-3">
                        <span className="elapsed text-xs" />
                        <div className="playback-seek">
                          <div className="playback-slider flex items-center">
                            <Skeleton className="h-1 w-full" />
                          </div>
                        </div>
                        <span className="duration text-xs" />
                      </div>
                    </div>
                  </div>
                  <div className="player-tools">
                    <span className="flex size-9 shrink-0 items-center justify-center">
                      <Skeleton className="size-4" />
                    </span>
                    <div className="volume-control">
                      <span className="flex size-9 items-center justify-center">
                        <Skeleton className="size-4" />
                      </span>
                      <div className="playback-seek">
                        <div className="playback-slider flex items-center">
                          <Skeleton className="h-1 w-full" />
                        </div>
                      </div>
                    </div>
                    <div id="detail-actions">
                      <div className="review-actions flex shrink-0 gap-1">
                        {[0, 1, 2].map((action) => (
                          <Skeleton key={action} className="size-9" />
                        ))}
                      </div>
                    </div>
                  </div>
                </div>
              )))}
        </footer>
      </div>
    </div>
  );
  const renderPlayerPanel = () => (
    <ErrorBoundary
      scope="the player"
      resetKey={library.playbackTrack?.track_id}
    >
      {renderPlayer()}
    </ErrorBoundary>
  );
  const playerPanel = renderPlayerPanel();
  const heading = view !== "dig" && (
    <h1 id="heading">{listening ? "Listen" : viewTitles[view]}</h1>
  );
  const settingsEntry = mobile && (
    <CompactSettings
      view={view}
      navigate={navigate}
      options={settingsViews.map(
        (target) => [target, viewTitles[target]] as const,
      )}
    />
  );
  const directory = listening || (view === "people" && !person);
  const renderHeader = () => (
    <Collapsible
      asChild
      open={listening ? library.filtersOpen : artistFiltersOpen}
      onOpenChange={listening ? library.setFiltersOpen : setArtistFiltersOpen}
    >
      <header
        className={`page-header ${settings ? "settings-header" : directory ? "listening-header artist-directory-header" : ""}`}
        hidden={!settings && !directory}
      >
        <div className="page-heading">
          {settings && settingsEntry}
          {heading}
          {directory && <MobileSettingsButton />}
        </div>
        {view === "people" && (
          <>
            <ArtistDirectorySearch
              filtersOpen={artistFiltersOpen}
              onToggleFilters={() => setArtistFiltersOpen((open) => !open)}
              onOpenFilters={() => setArtistFiltersOpen(true)}
            />
            <FilterPanel id="artist-filter-bar">
              <ArtistFilters />
            </FilterPanel>
          </>
        )}
        {listening && (
          <>
            <TrackFilterSearch
              disabled={trackFiltersDisabled}
              key={library.listView}
              tab={library.listView}
              filters={library.filters}
              onChange={library.setFilters}
              enabled={library.filtersOpen}
              onEnabledChange={library.setFiltersOpen}
            />
            <FilterPanel id="track-filter-bar">
              <TrackFilters
                disabled={trackFiltersDisabled}
                key={library.listView}
                tab={library.listView}
                filters={library.filters}
                onChange={library.setFilters}
              />
            </FilterPanel>
          </>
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
                  preloadView(target);
                  prefetch(target);
                }}
                onFocus={(event) => {
                  preloadView(target);
                  prefetch(target);
                  event.currentTarget.scrollIntoView({
                    block: "nearest",
                    inline: "nearest",
                  });
                }}
              >
                {settings && mobile ? (
                  <CompactTabLabel target={target} label={label} />
                ) : (
                  label
                )}
              </TabsTrigger>
            ))}
          </TabsList>
        )}
      </header>
    </Collapsible>
  );
  const pageHeader = renderHeader();
  const renderMain = () => (
    <main
      ref={observeMain}
      className={
        settings
          ? "settings-view"
          : view === "people" && person
            ? "person-view"
            : view === "queue" || view === "reviewed" || view === "downloads"
              ? "library-view"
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
  const workspace = (
    <WorkspacePanel settingsEntry={settingsEntry}>
      {renderMain()}
    </WorkspacePanel>
  );
  const content = (
    <div className="content-column">
      {mobile ? <ScreenTransition>{workspace}</ScreenTransition> : workspace}
      {playerPanel}
    </div>
  );
  // A desktop percentage can fall below the collapse threshold on tablet mount.
  function defaultInspectorLayout() {
    if (tablet) return undefined;
    return (
      inspectorLayout.defaultLayout ??
      (hasInspector && initialInspectorLayout
        ? initialInspectorLayout
        : undefined)
    );
  }
  const renderInspectorPanel = () => (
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
      <aside id="inspector" className={detailCollapsed ? "collapsed" : ""}>
        <div className="inspector-heading">
          <Button
            id="toggle-detail"
            variant="ghost"
            size="icon"
            aria-label={`${detailCollapsed ? "Expand" : "Collapse"} ${view === "downloads" ? "downloads" : view === "dig" ? "dig" : "player"} sidebar`}
            aria-expanded={!detailCollapsed}
            onClick={() => inspectorPanels.toggle(detailRef.current)}
          >
            {detailCollapsed ? <ChevronLeft /> : <ChevronRight />}
          </Button>
        </div>
        <ScrollArea
          className="inspector-scroll min-h-0 flex-1"
          viewportClassName="inspector-body"
          inert={detailCollapsed}
          aria-hidden={detailCollapsed}
        >
          {view === "dig" || view === "downloads" ? (
            <div ref={setDigSidebar} className="dig-panel-slot" />
          ) : (
            <ErrorBoundary
              scope="track details"
              resetKey={library.selected?.track_id}
            >
              <Inspector
                library={library}
                onPerson={selectPerson}
                play={playRelated}
              />
            </ErrorBoundary>
          )}
        </ScrollArea>
      </aside>
    </ResizablePanel>
  );
  const renderMobileInspector = () => (
    <SheetContent
      id="inspector"
      aria-modal="true"
      onEscapeKeyDown={(event) => {
        if (document.querySelector('[data-slot="play-queue"]'))
          event.preventDefault();
      }}
      onInteractOutside={(event) => {
        if (document.querySelector('[data-slot="play-queue"]'))
          event.preventDefault();
      }}
      onOpenAutoFocus={(event) => {
        event.preventDefault();
        document.getElementById("close-detail")?.focus();
      }}
      side="bottom"
      className={
        inspectSelection
          ? "h-[94dvh] rounded-t-2xl"
          : "now-playing-sheet h-dvh gap-0"
      }
      showCloseButton={false}
      onCloseAutoFocus={(event) => {
        event.preventDefault();
        const trigger = returnFocus.current;
        if (trigger?.isConnected && trigger !== document.body) trigger.focus();
        else if (inspectSelection)
          document
            .querySelector<HTMLButtonElement>(
              `.track-select[data-track-id="${library.selected?.track_id}"]`,
            )
            ?.focus();
        else
          document.querySelector<HTMLButtonElement>(".mini-identity")?.focus();
      }}
    >
      <div className="inspector-bar flex items-center justify-between border-b px-5 py-3">
        <SheetTitle>
          {inspectSelection ? "Track details" : "Now playing"}
        </SheetTitle>

        <Button
          id="close-detail"
          variant="ghost"
          onClick={() => setSheet(false)}
        >
          {inspectSelection ? (
            "Close"
          ) : (
            <>
              <ChevronDown />
              <span className="sr-only">Close</span>
            </>
          )}
        </Button>
      </div>
      <SheetDescription className="sr-only">
        Track details and playback controls
      </SheetDescription>
      <ScrollArea
        id="sheet-detail"
        className="min-h-0 flex-1"
        viewportClassName="px-5"
      >
        {!inspectSelection && playbackLibrary.selected && (
          <div id="sheet-embed" className="mobile-now-playing">
            <Inspector
              section="heading"
              onPlayingTrack={openPlayingTrack}
              library={playbackLibrary}
              onPerson={selectPerson}
              play={playRelated}
            />
            <Player
              compact
              library={playbackLibrary}
              navigate={navigatePlayback}
              onQueueSelect={selectPlaybackTrack}
              onPerson={selectPerson}
            />
          </div>
        )}
        {!inspectSelection && (
          <Button
            variant="ghost"
            ref={detailsToggle}
            className="details-toggle w-full"
            aria-expanded={detailsOpen}
            onClick={() => setDetailsOpen(!detailsOpen)}
          >
            Track details <ChevronDown aria-hidden="true" />
          </Button>
        )}
        {(inspectSelection || detailsOpen) && (
          <ErrorBoundary
            scope="track details"
            resetKey={library.selected?.track_id}
          >
            <Inspector
              section={inspectSelection ? "all" : "facts"}
              showPlayingReview={inspectSelection}
              library={inspectSelection ? library : playbackLibrary}
              onPerson={selectPerson}
              play={playRelated}
            />
          </ErrorBoundary>
        )}
      </ScrollArea>
      {inspectSelection && playbackLibrary.selected && (
        <div className="border-t px-4 py-2">
          <Player
            mini
            library={playbackLibrary}
            navigate={navigatePlayback}
            onTrack={() => {
              setInspectSelection(false);
              setDetailsOpen(false);
              saveLibraryLocation(view, { inspectSelection: false });
            }}
          />
        </div>
      )}
    </SheetContent>
  );
  const renderDesktopLayout = () => (
    <div className="desktop-body">
      <ResizablePanelGroup
        elementRef={panels.group}
        orientation="horizontal"
        className="shell"
        defaultLayout={layout.defaultLayout ?? initialLayout}
        onLayoutChanged={tablet ? undefined : layout.onLayoutChanged}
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
            if (
              !adapting.current &&
              !window.matchMedia(tabletQuery).matches &&
              window.innerWidth > 850
            )
              wideSizes.current.nav = size.inPixels;
            setNavCollapsed(size.inPixels < 100);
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
              defaultLayout={defaultInspectorLayout()}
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
                  const percentage = (inspectorWidth.current / width) * 100;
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
                if (
                  tablet ||
                  adapting.current ||
                  window.matchMedia(tabletQuery).matches
                )
                  return;
                if (present && inspectorWidth.current !== undefined)
                  wideSizes.current.detail = inspectorWidth.current;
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
                  {renderInspectorPanel()}
                </>
              )}
            </ResizablePanelGroup>
          </ScreenTransition>
        </ResizablePanel>
      </ResizablePanelGroup>
    </div>
  );
  return (
    <PlaybackProvider
      track={library.playbackTrack}
      onPrevious={selectPlaybackTrack}
      navigate={navigatePlayback}
      nextTrack={adjacentPlayableTrack(
        library.playbackTracks,
        library.playbackTrack?.track_id,
        1,
        library.playbackIncludesReviewed,
      )}
      autoplay={autoplay}
      onEnded={() => navigatePlayback(1)}
    >
      <div className="app-shell">
        <DownloadsToast
          visible={view === "downloads"}
          open={() => navigate("downloads")}
        />
        <DigProgressToast
          run={runs.run}
          error={runs.error}
          connection={runs.connection}
          onDigScreen={view === "dig"}
        />
        {mobile ? (
          <div className="mobile-body" ref={mobileBody}>
            {content}
            <div className="mobile-tabs">
              <div>{sidebar}</div>
            </div>
          </div>
        ) : (
          renderDesktopLayout()
        )}
        {mobile && (
          <Sheet open={sheet} onOpenChange={(open) => setSheet(open)}>
            {renderMobileInspector()}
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
        void queryClient.invalidateQueries({ queryKey: ["track"] });
        void queryClient.invalidateQueries({ queryKey: ["genres"] });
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
    <DownloadsProvider>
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
    </DownloadsProvider>
  );
}
export default function App() {
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="dark"
      enableSystem
      storageKey="crate-digger-theme"
    >
      <HighlightProvider>
        <TooltipProvider>
          <Application />
        </TooltipProvider>
      </HighlightProvider>
    </ThemeProvider>
  );
}

function panelSizes(navCollapsed: boolean, detailCollapsed: boolean) {
  return { nav: navCollapsed ? 64 : 224, detail: detailCollapsed ? 48 : 320 };
}

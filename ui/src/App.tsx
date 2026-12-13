import { MobilePanel, ScreenHeading, ScreenTabs } from "@/components/screen";
import { BrandMark } from "@/components/brand-mark";
import { filterControlsDisabled } from "@/lib/filters";
import { SetupPrompt, useSetup } from "@/components/setup";
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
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
import { Choice, ChoiceGroup } from "@/components/ui/choice-group";
import { AppearancePreview } from "@/components/appearance-preview";
import {
  HighlightProvider,
  highlights,
  useHighlight,
} from "@/components/highlight-provider";
import { queryClient, readStorage, writeStorage } from "@/lib/api";
import { saveLibraryLocation } from "@/lib/library-location";
import { flushDrafts } from "@/lib/autosave";
import type { Run, Track, View } from "@/lib/types";
import { mobileQuery, useMobile } from "@/hooks/use-mobile";
import { useDigVisit } from "@/hooks/use-dig-visit";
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
import { PlayerSheet } from "@/features/player-sheet";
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
  if (view === "queue" || view === "reviewed" || view === "settings") return;
  void pageLoaders[view]().catch(() => {});
}
import {
  type DownloadJob,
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
import {
  ReviewActions,
  Inspector,
  TrackList,
  useLibrary,
} from "@/features/library";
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
  SettingsDisclosure,
  SettingsIndex,
} from "@/features/compact-settings";
import { useMedia } from "@/hooks/use-media";
import { pageState, usePhoneLayer } from "@/hooks/use-phone-navigation";
import { WorkspaceHeader, WorkspacePanel } from "@/components/workspace-panel";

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
  settings: "Settings",
  security: "Account & sign-in",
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
  const requested = params.get("view") ?? pageState()?.landing;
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
        : window.matchMedia(mobileQuery).matches
          ? ("queue" as const)
          : ("dig" as const),
    person: Number(params.get("person")) || undefined,
  };
}
function useRoute() {
  const lastTabs = useRef(new Map<View, string>());
  const [route, setRoute] = useState(() => {
    const initial = readRoute();
    if (!new URLSearchParams(location.search).has("view"))
      history.replaceState({ ...pageState(), landing: initial.view }, "");
    return initial;
  });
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
    (view: View, person?: number, restoreTab = false) => {
      const current = readRoute();
      if (current.view === view && current.person === person) return;

      void flushDrafts();
      if (view === "settings" && settingsViews.includes(current.view)) {
        // Both the tab and the section's Back button return to the same index.
        // A deep-linked section has no index underneath it.
        if (pageState()?.from === "settings") history.back();
        else {
          history.replaceState(
            { from: pageState()?.from },
            "",
            "?view=settings",
          );
          commitRoute({ view, person });
        }
        return;
      }
      if (current.view === "dig" || current.view === "downloads")
        lastTabs.current.set(
          current.view,
          new URLSearchParams(location.search).get("tab") ?? "",
        );
      const params = new URLSearchParams({ view });
      if (
        restoreTab &&
        window.matchMedia(mobileQuery).matches &&
        lastTabs.current.get(view) === "history"
      )
        params.set("tab", "history");
      if (person) params.set("person", String(person));
      history.pushState(
        { from: current.view, personOrigin: view === "people" && !!person },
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
function downloadIndicator(jobs: DownloadJob[]) {
  return (
    jobs.filter(activeDownload).length ||
    (jobs.some(attentionDownload) ? "!" : undefined)
  );
}
function NavigationButton({
  view,
  label,
  badge,
  icon: Icon,
  active,
  collapsed,
  onClick,
  id,
}: {
  view: View;
  label: string;
  badge?: number | "!";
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
      aria-label={badge ? `${label} (${badge})` : label}
      aria-current={active ? "page" : undefined}
      variant={active ? "outline" : "ghost"}
      className={`nav-button ${active ? "active bg-control-selected not-disabled:not-aria-disabled:hover:bg-control-selected-hover dark:bg-control-selected dark:not-disabled:not-aria-disabled:hover:bg-control-selected-hover dark:focus-visible:border-ring" : ""}`}
      onClick={onClick}
      onPointerEnter={() => preloadView(view)}
      onFocus={() => preloadView(view)}
    >
      {badge ? (
        <span className="relative" aria-hidden="true">
          <Icon className="size-4" />
          <span className="nav-status">
            {typeof badge === "number" && badge > 99 ? "99+" : badge}
          </span>
        </span>
      ) : (
        <Icon className="size-4" />
      )}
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
      <ChoiceGroup
        className="appearance-choices"
        aria-labelledby="appearance-heading"
        value={theme ?? "dark"}
        onValueChange={setTheme}
      >
        {(["dark", "light", "system"] as const).map((value) => (
          <Choice key={value} value={value} className="appearance-choice">
            <AppearancePreview mode={value} />
            <span>{value[0].toUpperCase() + value.slice(1)}</span>
          </Choice>
        ))}
      </ChoiceGroup>
      <div className="space-y-3">
        <ChoiceGroup
          className="highlight-choices"
          aria-label="Highlight colour"
          value={highlight}
          onValueChange={(value) => {
            const selected = highlights.find((item) => item === value);
            if (selected) setHighlight(selected);
          }}
        >
          {highlights.map((value) => (
            <Choice key={value} value={value} className="highlight-choice">
              <Palette
                aria-hidden="true"
                className={`highlight-icon highlight-${value}`}
              />
              <span>{value[0].toUpperCase() + value.slice(1)}</span>
            </Choice>
          ))}
        </ChoiceGroup>
      </div>
    </section>
  );
}
function Shortcuts() {
  const mobile = useMobile();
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
        <dd>{mobile ? "Pass" : "Skip"}</dd>
        <dt>
          <kbd>D</kbd>
        </dt>
        <dd>Dislike</dd>
      </dl>
    </section>
  );
}
function usePlayerVisibility(
  mobile: boolean,
  selected: Track | null,
  autoplay: number,
  hasSession: boolean,
) {
  const [started, setStarted] = useState(false);
  const [closedPlayer, setClosedPlayer] = useState<number | null>(null);
  const showPlayer =
    !!selected &&
    (!mobile ||
      (isPlayable(selected) &&
        closedPlayer !== autoplay &&
        (autoplay > 0 || started || hasSession)));
  return { showPlayer, setStarted, setClosedPlayer };
}
function GeneralSettings() {
  const { theme } = useTheme();
  return (
    <MobilePanel variant="stack" className="general-settings space-y-10">
      <SettingsDisclosure
        title="Appearance"
        className="appearance-choice"
        detail={
          <span className="flex items-center gap-2 font-normal text-muted-foreground capitalize">
            <span className="size-3 rounded-full bg-primary" />
            {theme ?? "dark"}
          </span>
        }
      >
        <Appearance />
      </SettingsDisclosure>
      <MobilePanel variant="content">
        <Discovery />
      </MobilePanel>
      <SettingsDisclosure
        title="Keyboard shortcuts"
        className="compact-shortcuts"
      >
        <Shortcuts />
      </SettingsDisclosure>
    </MobilePanel>
  );
}
function hasOwnHeading(view: View, mobile: boolean, person?: number) {
  return view === "dig" || (view === "people" && !!person && mobile);
}
function workspaceView(mobile: boolean, requested: View) {
  return !mobile && requested === "settings" ? "discovery" : requested;
}

function Workspace({
  view: requestedView,
  person,
  navigate: navigateRoute,
  backFromPerson,
  preset,
  setPreset,
}: {
  view: View;
  person?: number;
  navigate: (view: View, person?: number, restoreTab?: boolean) => void;
  backFromPerson: () => void;
  preset?: string[];
  setPreset: (names?: string[]) => void;
}) {
  const mobile = useMobile();
  const view = workspaceView(mobile, requestedView);
  const listening = ["queue", "reviewed"].includes(view);
  const settings = [...settingsViews, "settings"].includes(view);
  const downloads = useDownloads();
  const setup = useSetup(view === "dig" || view === "connections");
  const [setupSkipped, setSetupSkipped] = useState(
    () => readStorage("setup-skipped") === "true",
  );
  const library = useLibrary(view),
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
  const trackFiltersDisabled = () =>
    filterControlsDisabled(
      library.queue?.total,
      library.filters,
      library.listPending && !(mobile && library.filters.length),
    );
  const navigate = useCallback(
    (target: View, person?: number, restoreTab = false) => {
      prefetch(target);
      navigateRoute(target, person, restoreTab);
    },
    [navigateRoute, prefetch],
  );
  const [autoplay, setAutoplay] = useState(0);
  const [trackLayer, showTrack] = usePhoneLayer("track");
  const sheet = mobile && !!trackLayer;
  const inspectSelection = trackLayer === "inspect";
  const expanded = trackLayer === "details";
  const detailsOpen = inspectSelection || expanded;

  const currentTrack = inspectSelection
    ? library.selected
    : playbackLibrary.selected;
  const screenLibrary = inspectSelection ? library : playbackLibrary;
  const restoreDetails = useCallback((root: HTMLDivElement | null) => {
    const viewport = root?.querySelector<HTMLElement>(
      '[data-slot="scroll-area-viewport"]',
    );
    if (!viewport) return;
    const top = pageState()?.detailScroll ?? 0;
    if (!top || !viewport.firstElementChild) return;
    const observer = new ResizeObserver(() => {
      viewport.scrollTop = top;
      if (viewport.scrollTop >= top - 1) observer.disconnect();
    });
    observer.observe(viewport.firstElementChild);
    const stop = () => observer.disconnect();
    viewport.addEventListener("pointerdown", stop, { once: true });
    return () => {
      observer.disconnect();
      viewport.removeEventListener("pointerdown", stop);
    };
  }, []);
  const returnFocus = useRef<HTMLElement | null>(null);

  function setSheet(value: boolean, inspect = false, details = false) {
    if (!value) {
      if (sheet) showTrack();
      return;
    }
    returnFocus.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    obscuredPlayerHeight.current =
      playerFooter.current?.getBoundingClientRect().height;
    showTrack(inspect ? "inspect" : details ? "details" : "player");
  }
  function inspectTrack(track: Track, items?: Track[]) {
    if (items) library.inspectHistory(track, items);
    setSheet(
      true,
      !showPlayer || track.track_id !== playbackLibrary.selected?.track_id,
      true,
    );
  }
  const [digSidebar, setDigSidebar] = useState<HTMLDivElement | null>(null);
  const digVisit = useDigVisit(view === "dig");
  const [artistFilters] = useArtistFilters();
  const {
    enabled: artistFiltersOpen,
    setEnabled: setArtistFiltersOpen,
    appliedFilters: appliedArtistFilters,
  } = useFilterWorkflow(artistFilters);
  const playerFooter = useRef<HTMLElement>(null);
  const mainRef = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    // The same scrolling element survives a route change. Clear the outgoing
    // offset before the new list or profile restores its own saved position.
    const main = mainRef.current;
    if (main && mobile && (listening || view === "people")) main.scrollTop = 0;
  }, [mobile, listening, view, person]);
  const observeMain = useCallback((main: HTMLElement | null) => {
    mainRef.current = main;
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
  useEffect(() => {
    const main = mainRef.current;
    if (!main || !mobile || !listening) return;
    const panel = main.closest(".main-panel");
    let last = main.scrollTop;
    let browsing = false;
    const begin = () => {
      browsing = true;
    };
    const scroll = () => {
      const top = main.scrollTop;
      if (!browsing) {
        last = top;
        return;
      }
      if (top > 64 && Math.abs(top - last) < 12) return;
      panel?.toggleAttribute("data-browsing", top > 64 && top > last);
      last = top;
    };
    // Restoring an existing list position should leave search available.
    main.addEventListener("pointerdown", begin);
    main.addEventListener("wheel", begin, { passive: true });
    main.addEventListener("keydown", begin);
    main.addEventListener("scroll", scroll);
    return () => {
      main.removeEventListener("pointerdown", begin);
      main.removeEventListener("wheel", begin);
      main.removeEventListener("keydown", begin);
      main.removeEventListener("scroll", scroll);
      panel?.removeAttribute("data-browsing");
    };
  }, [mobile, listening, view]);
  const obscuredPlayerHeight = useRef<number | undefined>(undefined);
  const tablet = useMedia(tabletQuery);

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
    else {
      // Fresh profile selections start at the portrait. Reload and Back
      // bypass this handler and retain the reader's position.
      if (mobile) saveLibraryLocation(`artist-${id}`, { scrollTop: 0 });
      if (sheet) {
        const detailScroll =
          document.querySelector(
            "#sheet-detail [data-slot=scroll-area-viewport]",
          )?.scrollTop ?? 0;
        history.replaceState({ ...pageState(), detailScroll }, "");
      }
      navigate("people", id);
    }
  };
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
        pageState()?.topLayer !== (inspectSelection ? "track" : "queue")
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
  const downloadStatus = downloadIndicator(downloads.jobs);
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
                !mobile && target === "downloads" && downloadStatus
                  ? `Downloads (${downloadStatus})`
                  : label
              }
              badge={
                mobile && target === "downloads" ? downloadStatus : undefined
              }
              icon={Icon}
              active={
                view === target || (target === "queue" && view === "reviewed")
              }
              collapsed={navCollapsed && !mobile}
              onClick={() => {
                const destination =
                  mobile && target === "queue" ? library.listView : target;
                if (mobile && destination === view && !person) {
                  mainRef.current?.scrollTo(0, 0);
                  return;
                }
                if (target === "dig") setPreset(undefined);
                navigate(destination, undefined, true);
              }}
            />
          ))}
        {mobile && (
          <NavigationButton
            id="mobile-settings"
            view="settings"
            label="Settings"
            icon={Settings}
            active={settings}
            collapsed={false}
            onClick={() => {
              if (view === "settings") mainRef.current?.scrollTo(0, 0);
              else navigate("settings");
            }}
          />
        )}
      </nav>
      {!mobile && (
        <div className="sidebar-bottom">
          <NavigationButton
            view="discovery"
            label="Settings"
            icon={Settings}
            active={settings}
            collapsed={navCollapsed}
            onClick={() => navigate("discovery")}
          />
        </div>
      )}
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
    if (mobile && sheet) {
      if (target === view) setSheet(false);
      else navigate(target);
    } else navigate(target);
  };
  const { showPlayer, setStarted, setClosedPlayer } = usePlayerVisibility(
    mobile,
    playbackLibrary.selected,
    autoplay,
    library.hasSession,
  );
  const player = showPlayer && (
    <Player
      mini={mobile}
      onDismiss={mobile ? () => setClosedPlayer(autoplay) : undefined}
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
  function pendingSetup() {
    return (
      view === "dig" &&
      (setup.isPending ||
        (setup.isFetching && setup.data?.setup?.needed && !setupSkipped))
    );
  }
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
          onOpen={(track) => {
            if (mobile) inspectTrack(track);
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
            {view === "settings" ? (
              <SettingsIndex
                navigate={navigate}
                options={settingsViews.map(
                  (target) => [target, viewTitles[target]] as const,
                )}
              />
            ) : pendingSetup() ? (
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
                visit={digVisit}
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
                select={mobile ? inspectTrack : library.playHistory}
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
              <GeneralSettings />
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
  function tabsForView(): View[] {
    return view === "settings"
      ? ["settings"]
      : settings
        ? settingsViews
        : ["queue", "reviewed"];
  }
  const tabOptions = tabsForView().map(
    (target) => [target, viewTitles[target]] as const,
  );
  function isPlayerLoading() {
    return !mobile && listening && library.listPending && !library.error;
  }
  const playerLoading = isPlayerLoading();
  const renderPlayer = () => (
    <div className="player-slot" data-open={showPlayer || playerLoading}>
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
  const directory = listening || (view === "people" && !person);
  const HeaderTabs = settings ? TabsList : ScreenTabs;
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
        {!hasOwnHeading(view, mobile, person) && (
          <ScreenHeading
            leading={
              mobile &&
              settings && <CompactSettings view={view} navigate={navigate} />
            }
          >
            {listening ? "Listen" : viewTitles[view]}
          </ScreenHeading>
        )}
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
              disabled={trackFiltersDisabled()}
              key={library.listView}
              tab={library.listView}
              filters={library.filters}
              onChange={library.setFilters}
              enabled={library.filtersOpen}
              onEnabledChange={library.setFiltersOpen}
            />
            <FilterPanel id="track-filter-bar">
              <TrackFilters
                disabled={trackFiltersDisabled()}
                total={library.listPending ? undefined : library.queue?.total}
                key={library.listView}
                tab={library.listView}
                filters={library.filters}
                onChange={library.setFilters}
              />
            </FilterPanel>
          </>
        )}
        {((settings && !mobile) || listening) && (
          <HeaderTabs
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
                {label}
              </TabsTrigger>
            ))}
          </HeaderTabs>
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
    <WorkspacePanel openTrack={mobile ? inspectTrack : undefined}>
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
    <PlayerSheet
      open={sheet}
      inspecting={inspectSelection}
      details={detailsOpen}
      library={screenLibrary}
      onQueueSelect={selectPlaybackTrack}
      onClose={() => setSheet(false)}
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
      <ScrollArea
        id="sheet-detail"
        type="scroll"
        ref={restoreDetails}
        className="min-h-0 flex-1"
        viewportClassName="px-5"
      >
        <div id="sheet-embed" className="mobile-now-playing">
          <Inspector
            section="heading"
            showPlayingReview
            onPlayingTrack={inspectSelection ? undefined : openPlayingTrack}
            library={screenLibrary}
            onPerson={selectPerson}
            play={playRelated}
          />
          {inspectSelection && currentTrack ? (
            <>
              {isPlayable(currentTrack) ? (
                <Button
                  variant="primary"
                  className="w-full"
                  onClick={() => {
                    if (listening) library.playTrack(currentTrack.track_id);
                    else library.playHistory(currentTrack, library.tracks);
                    setAutoplay((value) => value + 1);
                    showTrack("player");
                  }}
                >
                  Play this track
                </Button>
              ) : (
                <p className="text-sm text-muted-foreground">
                  No listening link yet
                </p>
              )}
              {!currentTrack.owned && !library.detail.data?.owned && (
                <ReviewActions
                  track={currentTrack}
                  library={library}
                  labelled
                />
              )}
            </>
          ) : (
            <Player
              compact
              library={playbackLibrary}
              navigate={navigatePlayback}
              onQueueSelect={selectPlaybackTrack}
              onPerson={selectPerson}
            />
          )}
        </div>
        {!inspectSelection && (
          <Button
            variant="ghost"
            className="details-toggle w-full"
            aria-expanded={expanded}
            onClick={() => {
              showTrack(expanded ? "player" : "details");
              document
                .querySelector("#sheet-detail [data-slot=scroll-area-viewport]")
                ?.scrollTo(0, 0);
            }}
          >
            Track details <ChevronDown aria-hidden="true" />
          </Button>
        )}
        {detailsOpen && (
          <ErrorBoundary
            scope="track details"
            resetKey={currentTrack?.track_id}
          >
            <Inspector
              section="facts"
              library={screenLibrary}
              onPerson={selectPerson}
              play={playRelated}
            />
          </ErrorBoundary>
        )}
      </ScrollArea>
      {inspectSelection && showPlayer && (
        <div className="border-t px-4 py-2">
          <Player
            mini
            library={playbackLibrary}
            navigate={navigatePlayback}
            onTrack={() => setSheet(true)}
          />
        </div>
      )}
    </PlayerSheet>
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
      showCurrent={mobile && showPlayer}
      onStarted={() => {
        setStarted(true);
        setClosedPlayer(null);
      }}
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
          <div className="mobile-body">
            {content}
            <div className="mobile-tabs">
              <div>{sidebar}</div>
            </div>
          </div>
        ) : (
          renderDesktopLayout()
        )}
        {mobile && renderMobileInspector()}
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

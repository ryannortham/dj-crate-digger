import { MobilePanel, ScreenHeading, ScreenTabs } from "@/components/screen";
import { restartScrollingTitles } from "@/components/scrolling-title";
import { BrandMark, SettingsNavigation } from "@/components/brand-mark";
import { filterControlsDisabled } from "@/lib/filters";
import { SetupPrompt, useSetup } from "@/components/setup";
import {
  lazy,
  type ReactNode,
  Suspense,
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  Disc3,
  Download,
  ChevronLeft,
  ChevronRight,
  ListMusic,
  Palette,
  Search,
  Pickaxe,
  Settings,
  Users,
} from "lucide-react";
import { useDefaultLayout, usePanelRef } from "react-resizable-panels";
import { OwnerBoundary } from "@/components/owner-boundary";
import { ExitConfirmation } from "@/components/exit-confirmation";
import { useTheme } from "next-themes";
import { Choice, ChoiceGroup } from "@/components/ui/choice-group";
import { AppearancePreview } from "@/components/appearance-preview";
import {
  HighlightProvider,
  highlights,
  useHighlight,
} from "@/components/highlight-provider";
import { queryClient, readStorage, writeStorage } from "@/lib/api";
import { isDigRun } from "@/lib/runs";
import { saveLibraryLocation } from "@/lib/library-location";
import { flushDrafts } from "@/lib/autosave";
import type { Run, Track, View } from "@/lib/types";
import { mobileQuery, useMobile } from "@/hooks/use-mobile";
import { useWakeLockPreference } from "@/hooks/use-screen-wake-lock";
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
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/toast";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { usePullRefresh } from "@/features/queue-refresh";
import { QueueDock } from "@/features/play-queue";
import { PhoneListening } from "@/features/player-sheet";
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
  grouping: () =>
    import("@/features/grouping").then((module) => ({
      default: module.Grouping,
    })),
  activity: () =>
    import("@/features/activity").then((module) => ({
      default: module.Activity,
    })),
  security: () =>
    import("@/features/security").then((module) => ({
      default: module.Security,
    })),
};
const Connections = lazy(pageLoaders.connections);
const Discovery = lazy(pageLoaders.discovery);
const Grouping = lazy(pageLoaders.grouping);
const Activity = lazy(pageLoaders.activity);
const Security = lazy(pageLoaders.security);
import { Dig, prefetchDig } from "@/features/dig";
import { People, prefetchPeopleDirectory } from "@/features/people";
import {
  Downloads,
  prefetchDownloads,
  useDownloadVisit,
} from "@/features/downloads";
function preloadView(view: View, person?: number) {
  if (view === "dig") {
    void prefetchDig().catch(() => {});
    return;
  }
  if (view === "people") {
    if (person === undefined) void prefetchPeopleDirectory().catch(() => {});
    return;
  }
  if (view === "downloads") {
    void prefetchDownloads().catch(() => {});
    return;
  }
  if (
    view === "queue" ||
    view === "reviewed" ||
    view === "settings" ||
    view === "appearance"
  )
    return;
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
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Inspector, TrackList, useLibrary } from "@/features/library";
import { isPlayable } from "@/features/playback-tracks";
import {
  Player,
  MiniPlayback,
  PlaybackProvider,
  usePlaybackActions,
} from "@/features/playback";
import { ErrorBoundary } from "@/components/error-boundary";
import { CompactSettings, SettingsIndex } from "@/features/compact-settings";
import { useMedia } from "@/hooks/use-media";
import {
  pageState,
  backPage,
  pushPage,
  openPlayerPage,
  closePlayerPage,
  openCurrentTab,
  replaceDetailTrack,
  usePlayerNavigation,
} from "@/hooks/use-phone-navigation";
import { WorkspaceHeader, WorkspacePanel } from "@/components/workspace-panel";

// Allow the inspector once Genre fits, but keep the navigation rail until
// Last played also fits. Both thresholds include the workspace gutters.
const workspaceMinimum = 736;
const expandedNavMinimum = 880;
const defaultNavWidth = 224;
const defaultInspectorWidth = 320;
const settingsViews: View[] = [
  "security",
  "appearance",
  "connections",
  "discovery",
  "grouping",
  "activity",
];
const viewTitles: Record<View, string> = {
  settings: "Crate Digger",
  security: "Account",
  appearance: "Appearance",
  downloads: "Downloads",
  dig: "New Dig",
  queue: "New",
  reviewed: "Reviewed",
  people: "Artists",
  discovery: "Discovery",
  connections: "Connections",
  grouping: "Grouping",
  activity: "Logs",
};
const navigation = [
  ["queue", "Listen", ListMusic],
  ["dig", "New Dig", Pickaxe],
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
      view && Object.hasOwn(viewTitles, view)
        ? (view as View)
        : ("queue" as const),
    person: Number(params.get("person")) || undefined,
  };
}
function routeDirection(
  from: ReturnType<typeof readRoute>,
  to: ReturnType<typeof readRoute>,
) {
  if (to.view === "people" && to.person && !from.person) return "forward";
  if (from.view === "people" && from.person && !to.person) return "back";
  if (matchMedia(mobileQuery).matches) {
    if (from.view === "settings" && settingsViews.includes(to.view))
      return "forward";
    if (to.view === "settings" && settingsViews.includes(from.view))
      return "back";
  }
}

function useRoute() {
  const lastTabs = useRef(new Map<View, string>());
  const [route, setRoute] = useState(readRoute);
  const commit = useScreenTransition(route, setRoute);
  const commitRoute = useCallback(
    (current: typeof route, next: typeof route) => {
      commit(next, routeDirection(current, next));
    },
    [commit],
  );
  // Keep one listener across commits. Re-subscribing on a route change
  // can cancel a Forward event queued immediately after Back.
  const restoreRoute = useEffectEvent(() => {
    const next = readRoute();
    if (next.view !== route.view || next.person !== route.person)
      commitRoute(route, next);
  });
  useEffect(() => {
    let frame: number;
    const pop = () => {
      // React commits popstate updates eagerly, bypassing ViewTransition.
      // Leave that event before using the shared animated navigation path.
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => restoreRoute());
    };
    window.addEventListener("popstate", pop);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("popstate", pop);
    };
  }, []);
  const navigate = useCallback(
    (view: View, person?: number, restoreTab = false) => {
      const current = readRoute();
      const { from, topLayer } = pageState() ?? {};
      // Opening Settings over a phone sheet preserves that sheet for Back,
      // even if the underlying route is itself a Settings page.
      const fromSheet = view === "settings" && !!topLayer;
      if (!fromSheet && current.view === view && current.person === person)
        return;

      void flushDrafts();
      if (
        !fromSheet &&
        view === "settings" &&
        settingsViews.includes(current.view)
      ) {
        // Both the logo and the section's Back button return to the same index.
        // A deep-linked section has no index underneath it.
        if (from === "settings") backPage();
        else {
          history.replaceState(
            { from, backStack: pageState()?.backStack },
            "",
            "?view=settings",
          );
          commitRoute(current, { view, person });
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
      pushPage(
        { from: current.view, personOrigin: view === "people" && !!person },
        `?${params}`,
      );
      commitRoute(current, { view, person });
    },
    [commitRoute],
  );
  const backFromPerson = useCallback(() => {
    const state = pageState();
    if (state?.personOrigin) {
      void flushDrafts();
      backPage();
    } else navigate("people");
  }, [navigate]);
  return { ...route, navigate, backFromPerson };
}
function downloadIndicator(jobs: DownloadJob[]) {
  const active = jobs.filter(activeDownload).length;
  const issues = jobs.filter(attentionDownload).length;
  return {
    badge: active || (issues ? ("!" as const) : undefined),
    summary: [
      active && `${active} active`,
      issues && `${issues} ${issues === 1 ? "issue" : "issues"}`,
    ]
      .filter(Boolean)
      .join(" · "),
  };
}
function NavigationButton({
  view,
  label,
  badge,
  summary,
  icon: Icon,
  active,
  collapsed,
  onClick,
  onPreload,
  id,
}: {
  view: View;
  label: string;
  badge?: number | "!";
  summary?: string;
  icon: typeof Search;
  active: boolean;
  collapsed: boolean;
  onClick: React.MouseEventHandler<HTMLButtonElement>;
  onPreload?: () => void;
  id?: string;
}) {
  const preload = () => {
    preloadView(view);
    onPreload?.();
  };
  const button = (
    <Button
      id={id}
      data-view={view}
      aria-label={
        summary ? `${label}, ${summary}` : badge ? `${label} (${badge})` : label
      }
      aria-current={active ? "page" : undefined}
      variant={active ? "default" : "ghost"}
      className={active ? "nav-button active" : "nav-button"}
      onClick={onClick}
      onPointerEnter={preload}
      onFocus={preload}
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
        {summary && !collapsed && (
          <span className="block text-left text-xs text-muted-foreground">
            {summary}
          </span>
        )}
      </span>
    </Button>
  );
  return (
    <Tooltip>
      <TooltipTrigger asChild>{button}</TooltipTrigger>
      {collapsed && (
        <TooltipContent side="right">
          {summary ? `${label} · ${summary}` : label}
        </TooltipContent>
      )}
    </Tooltip>
  );
}

function Appearance({
  keepAwake,
  onKeepAwakeChange,
}: ReturnType<typeof useWakeLockPreference>) {
  const { theme, setTheme } = useTheme();
  const { highlight, setHighlight } = useHighlight();
  return (
    <MobilePanel
      variant="stack"
      className="appearance-settings flex flex-col gap-10"
    >
      <MobilePanel className="space-y-3">
        <h2 id="theme-heading" className="text-lg font-semibold">
          Theme
        </h2>
        <ChoiceGroup
          className="appearance-choices"
          aria-labelledby="theme-heading"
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
      </MobilePanel>
      <MobilePanel className="space-y-3">
        <h2 id="accent-heading" className="text-lg font-semibold">
          Accent colour
        </h2>
        <ChoiceGroup
          className="highlight-choices"
          aria-labelledby="accent-heading"
          value={highlight}
          onValueChange={(value) => {
            const selected = highlights.find((item) => item === value);
            if (selected) setHighlight(selected);
          }}
        >
          {highlights.map((value) => {
            const Icon = value === "dynamic" ? Disc3 : Palette;
            return (
              <Choice key={value} value={value} className="highlight-choice">
                <Icon
                  aria-hidden="true"
                  className={`highlight-icon highlight-${value}`}
                />
                <span>{value[0].toUpperCase() + value.slice(1)}</span>
              </Choice>
            );
          })}
        </ChoiceGroup>
      </MobilePanel>
      {keepAwake !== undefined && (
        <MobilePanel variant="list">
          <label
            htmlFor="keep-awake"
            data-mobile-trigger
            className="flex items-center justify-between gap-4"
          >
            Keep screen awake during playback
            <Switch
              id="keep-awake"
              checked={keepAwake}
              onCheckedChange={onKeepAwakeChange}
            />
          </label>
        </MobilePanel>
      )}
    </MobilePanel>
  );
}
function usePlayerVisibility(
  mobile: boolean,
  selected: Track | null,
  autoplay: number,
  hasSession: boolean,
  inspecting: Track | null,
) {
  const [started, setStarted] = useState(false);
  const [closedPlayer, setClosedPlayer] = useState<number | null>(null);
  const showPlayer =
    !!selected &&
    (!mobile ||
      (isPlayable(selected) &&
        closedPlayer !== autoplay &&
        (autoplay > 0 || started || hasSession)));
  const docked = showPlayer && selected.track_id === inspecting?.track_id;
  return {
    showPlayer,
    docked,
    footerVisible: showPlayer && !docked,
    setStarted,
    setClosedPlayer,
  };
}
function hasOwnHeading(view: View, mobile: boolean, person?: number) {
  return view === "dig" || (view === "people" && !!person && mobile);
}
function workspaceView(mobile: boolean, requested: View) {
  return !mobile && requested === "settings" ? settingsViews[0] : requested;
}

function blocksWorkspaceShortcut(event: KeyboardEvent) {
  const target = event.target as HTMLElement;
  const grip = target.closest(".queue-grip");
  return (
    event.ctrlKey ||
    event.metaKey ||
    event.altKey ||
    (grip &&
      (event.key !== "Escape" ||
        grip.getAttribute("aria-pressed") === "true")) ||
    target.closest(
      "input,textarea,select,[contenteditable],[role=combobox],[role=slider],[role=radio],[role=tab]",
    ) ||
    document.querySelector(
      '[role="dialog"]:not([data-slot="sheet-content"]):not([data-slot="toast"]),[role="alertdialog"]:not([data-slot="toast"])',
    )
  );
}

function inspectorTitleVisible() {
  const title = document.querySelector("#inspector #detail-heading h2");
  if (!title || title.closest("[inert]")) return false;
  const { x, y, width, height } = title.getBoundingClientRect();
  return title.contains(
    document.elementFromPoint(x + width / 2, y + height / 2),
  );
}

// The selected row can scroll out of view while the inspector is pinned to
// the queue. Reveal the target before accepting a shortcut in that case.
function targetReviewRow(
  main: HTMLElement | null,
  id: number,
  action: "navigate" | "review",
) {
  const button = main?.querySelector<HTMLElement>(`[data-track-id="${id}"]`);
  const row = button?.closest(".track-row");
  if (!main || !button || !row || row.closest("[inert]")) return false;

  const viewport = main.getBoundingClientRect();
  const top =
    main.querySelector(".list-heading")?.getBoundingClientRect().bottom ??
    viewport.top;
  const bounds = row.getBoundingClientRect();
  if (action === "review") {
    const identity = button.getBoundingClientRect();
    if (identity.top >= top && identity.bottom <= viewport.bottom) return true;
    if (inspectorTitleVisible()) return true;
    toast.add({
      id: "review-target",
      description: "Selected track shown. Press again to review.",
      timeout: 3000,
    });
  }
  button.focus({ preventScroll: true });
  if (bounds.top < top) main.scrollTop += bounds.top - top;
  else if (bounds.bottom > viewport.bottom)
    main.scrollTop += bounds.bottom - viewport.bottom;
  return false;
}

function listeningLayout(
  navigation: ReturnType<typeof usePlayerNavigation>,
  mobile: boolean,
  listening: boolean,
) {
  // Listen already has a permanent desktop inspector. Other views keep
  // the same detail history entry when switching between sheet and page.
  const detailSheet = !mobile && !listening && navigation.page === "details";
  return {
    detailSheet,
    sheet: mobile && navigation.modal,
    destination: mobile ? navigation.destination : undefined,
    detailTrack: mobile || detailSheet ? navigation.detailTrack : undefined,
  };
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
  const wakeLock = useWakeLockPreference();
  const view = workspaceView(mobile, requestedView);
  const listening = ["queue", "reviewed"].includes(view);
  const settings = [...settingsViews, "settings"].includes(view);
  const downloads = useDownloads();
  const setup = useSetup(true);
  const [setupSkipped, setSetupSkipped] = useState(
    () => readStorage("setup-skipped") === "true",
  );
  const playerNavigation = usePlayerNavigation();
  const [mobileBody, setMobileBody] = useState<HTMLDivElement | null>(null);
  // Include safe-area padding and the actual height of the optional mini player.
  useLayoutEffect(() => {
    if (!mobileBody) return;
    const bars = mobileBody.querySelectorAll(".player-slot, .mobile-tabs");
    const measure = () => {
      let height = 0;
      for (const bar of bars) height += bar.getBoundingClientRect().height;
      mobileBody.style.setProperty("--bottom-bars", `${height}px`);
    };
    const observer = new ResizeObserver(measure);
    bars.forEach((bar) => observer.observe(bar));
    measure();
    return () => observer.disconnect();
  }, [mobileBody]);
  const { sheet, destination, detailSheet, detailTrack } = listeningLayout(
    playerNavigation,
    mobile,
    listening,
  );
  const detailsOpen = destination === "details";
  const library = useLibrary(view, detailTrack);
  const runs = useRuns();
  useEffect(() => {
    if (view === "dig") void prefetchDig().catch(() => {});
  }, [view]);
  useEffect(() => {
    if (view === "downloads" && downloads.loaded && !downloads.enabled)
      navigateRoute("connections");
  }, [view, downloads.enabled, downloads.loaded, navigateRoute]);
  const { prefetch } = library;
  const trackFiltersDisabled = () =>
    filterControlsDisabled(
      library.queue?.total,
      library.filters,
      library.listPending && !(mobile && library.filters.length),
    );
  const navigate = useCallback(
    (target: View, person?: number, restoreTab = false) => {
      preloadView(target, person);
      prefetch(target);
      navigateRoute(target, person, restoreTab);
    },
    [navigateRoute, prefetch],
  );
  const playbackActions = usePlaybackActions(library);
  const {
    autoplay,
    playTrack,
    playHistory,
    playRelated,
    selectPlaybackTrack,
    advancePlayback,
    previousInQueue,
    nextTrack,
    followingTrack,
    continuation,
  } = playbackActions;
  const returnFocus = useRef<HTMLElement | null>(null);

  useLayoutEffect(() => {
    if (!mobile || sheet) return;
    if (destination) {
      if (playerNavigation.from === "genre")
        document
          .querySelector<HTMLElement>("#inspector .genre-action")
          ?.focus({ preventScroll: true });
      return;
    }
    if (
      playerNavigation.from !== "details" &&
      playerNavigation.from !== "queue"
    )
      return;
    const trigger = returnFocus.current;
    if (trigger?.isConnected && trigger !== document.body)
      trigger.focus({ preventScroll: true });
    else
      document
        .querySelector<HTMLElement>(".track-row.selected .track-select")
        ?.focus({ preventScroll: true });
  }, [mobile, sheet, destination, playerNavigation.from]);

  function openTrackPage(page: "details" | "player", trackId?: number) {
    if (destination) rememberPlayerScroll();
    else if (!sheet) {
      returnFocus.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
    }
    if (!sheet) {
      obscuredPlayerHeight.current =
        playerFooter.current?.getBoundingClientRect().height;
    }
    openPlayerPage(page, trackId);
  }
  function inspectTrack(track: Track, items?: Track[]) {
    library.inspect(track, items);
    openTrackPage("details", track.track_id);
  }
  const [digSidebar, setDigSidebar] = useState<HTMLDivElement | null>(null);
  const digVisit = useDigVisit(view === "dig");
  const pull = usePullRefresh(
    mobile ? view : undefined,
    library,
    digVisit.deck,
  );
  const downloadVisit = useDownloadVisit(view === "downloads");
  const [artistFilters] = useArtistFilters();
  const {
    enabled: artistFiltersOpen,
    setEnabled: setArtistFiltersOpen,
    appliedFilters: appliedArtistFilters,
  } = useFilterWorkflow(artistFilters);
  const playerFooter = useRef<HTMLElement>(null);
  const mainRef = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    // TrackList sets its own offset before paint. Only clear the outgoing
    // offset here for the artist directory and profiles.
    const main = mainRef.current;
    if (main && mobile && view === "people") main.scrollTop = 0;
  }, [mobile, view, person]);
  const obscuredPlayerHeight = useRef<number | undefined>(undefined);
  const compactDesktop = useMedia(
    `(max-width: ${workspaceMinimum + defaultNavWidth + defaultInspectorWidth - 1}px)`,
  );
  const { pinned, setQueueTarget, queueDock } = useQueueDock(
    view,
    listening,
    library.playbackTrack,
  );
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
  const {
    hasInspector,
    inspectorMode,
    detailRef,
    detailCollapsed,
    inspectorPanels,
    inspectorWidth,
    initialWidth,
    toggleDetail,
    rememberWidth,
  } = useInspectorWidth({
    view,
    mobile,
    pinned,
    listening,
    show: showInspector(),
    compact: compactDesktop,
  });
  const [navWidth, setNavWidth] = useState(defaultNavWidth);
  // Custom panel sizes may trade away the date column. Don't collapse the
  // rail in the middle of a resize unless Genre would also disappear.
  const wideLayoutMinimum = Math.max(
    expandedNavMinimum + defaultNavWidth + defaultInspectorWidth,
    workspaceMinimum +
      navWidth +
      Math.max(defaultInspectorWidth, inspectorWidth),
  );
  const compactNavQuery = `(max-width: ${wideLayoutMinimum - 1}px)`;
  const compactNav = useMedia(compactNavQuery);
  const [navCollapsed, setNavCollapsed] = useState(
    () => readStorage("crate-digger-nav-collapsed") === "true",
  );
  const navRef = usePanelRef();
  const panels = usePanelMotion();
  const initialNav = useRef(navCollapsed ? 64 : defaultNavWidth);
  const wideNav = useRef(initialNav.current);
  const adapting = useRef(false);
  useLayoutEffect(() => {
    if (mobile) return;
    if (compactNav) {
      adapting.current = true;
      navRef.current?.collapse();
    } else if (adapting.current) {
      navRef.current?.resize(wideNav.current);
      adapting.current = false;
    }
  }, [compactNav, mobile, navRef]);
  useEffect(() => {
    if (!compactNav && !mobile)
      writeStorage("crate-digger-nav-collapsed", String(navCollapsed));
  }, [navCollapsed, compactNav, mobile]);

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
  const openDig = (names?: string[]) => {
    setPreset(names);
    navigate("dig");
  };
  function rememberPlayerScroll() {
    if (!destination) return;
    const viewport = document.querySelector(
      playerNavigation.page === "queue"
        ? "#inspector .play-queue-scroll"
        : "#sheet-detail [data-slot=scroll-area-viewport]",
    );
    history.replaceState(
      {
        ...pageState(),
        playerScroll: viewport?.scrollTop ?? 0,
        queueScrollTrack:
          destination === "queue" ? library.playbackTrack?.track_id : undefined,
      },
      "",
    );
  }
  function openSettings() {
    if (view === "settings" && !pageState()?.topLayer) {
      mainRef.current?.scrollTo(0, 0);
      return;
    }
    rememberPlayerScroll();
    navigate("settings");
  }
  const selectPerson = (id?: number) => {
    if (id === undefined) backFromPerson();
    else {
      // Fresh profile selections start at the portrait. Reload and Back
      // bypass this handler and retain the reader's position.
      if (mobile) saveLibraryLocation(`artist-${id}`, { scrollTop: 0 });
      rememberPlayerScroll();
      navigate("people", id);
    }
  };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (sheet || blocksWorkspaceShortcut(event)) return;
      if (
        destination &&
        event.key === "Escape" &&
        !event.defaultPrevented &&
        !document.querySelector(
          '[role="tooltip"], [role="menu"], [data-slot="popover-content"]',
        )
      ) {
        event.preventDefault();
        closePlayerPage();
        return;
      }
      if (!listening) return;
      if (
        ["l", "s", "d"].includes(event.key.toLowerCase()) &&
        library.selected
      ) {
        event.preventDefault();
        if (
          event.repeat ||
          (!mobile &&
            !targetReviewRow(
              mainRef.current,
              library.selected.track_id,
              "review",
            ))
        )
          return;
        toast.close("review-target");
        void library.review(
          library.selected,
          ({ l: "up", s: "dismiss", d: "down" } as const)[
            event.key.toLowerCase() as "l" | "s" | "d"
          ],
        );
      }
      if (!detailsOpen && ["ArrowDown", "ArrowUp"].includes(event.key)) {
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
          if (mobile) {
            mainRef.current
              ?.querySelector(`[data-track-id="${track.track_id}"]`)
              ?.scrollIntoView({ block: "nearest" });
          } else targetReviewRow(mainRef.current, track.track_id, "navigate");
        }
      }
    };
    // Drawer primitives stop arrow-key bubbling; handle listening shortcuts in capture.
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [library, listening, sheet, detailsOpen, destination, mobile]);
  const { load } = library;
  const refreshedRun = useRef<number | string | null>(null);
  useEffect(() => {
    if (
      runs.run?.status === "done" &&
      isDigRun(runs.run.kind) &&
      refreshedRun.current !== runs.run.id
    ) {
      refreshedRun.current = runs.run.id;
      void load();
    }
  }, [load, runs.run]);
  const renderBrand = () => (
    <a
      href="?view=queue"
      className="brand"
      aria-label="Crate Digger"
      onClick={(event) => {
        event.preventDefault();
        navigate("queue");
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
              label={label}
              badge={
                target === "downloads" && (mobile || navCollapsed)
                  ? downloadStatus.badge
                  : undefined
              }
              summary={
                !mobile && target === "downloads"
                  ? downloadStatus.summary
                  : undefined
              }
              icon={Icon}
              active={
                view === target || (target === "queue" && view === "reviewed")
              }
              collapsed={navCollapsed && !mobile}
              onPreload={() => {
                const tab =
                  mobile && target === "queue" ? library.listView : target;
                if (tab === "queue" || tab === "reviewed")
                  library.prefetch(tab);
              }}
              onClick={(event) => {
                const tab =
                  mobile && target === "queue" ? library.listView : target;
                if (destination) {
                  rememberPlayerScroll();
                  returnFocus.current = event.currentTarget;
                  event.currentTarget.focus({ preventScroll: true });
                }
                if (mobile && tab === view && !person) {
                  if (tab === "dig" && mainRef.current)
                    restartScrollingTitles(mainRef.current);
                  if (destination) openCurrentTab();
                  else mainRef.current?.scrollTo(0, 0);
                  return;
                }
                if (target === "dig") setPreset(undefined);
                navigate(tab, undefined, true);
              }}
            />
          ))}
      </nav>
      {!mobile && (
        <div className="sidebar-bottom">
          <NavigationButton
            view={settingsViews[0]}
            label="Settings"
            icon={Settings}
            active={settings}
            collapsed={navCollapsed}
            onClick={() => navigate(settingsViews[0])}
          />
        </div>
      )}
    </aside>
  );
  const openPlayingTrack = (track: Track) => {
    const current = library.playbackDetail.data;
    const target = (
      current?.track_id === track.track_id ? current.verdict : track.verdict
    )
      ? "reviewed"
      : "queue";
    library.revealTrack(track, target);
    if (mobile && sheet) {
      if (target === view) closePlayerPage();
      else navigate(target);
    } else navigate(target);
  };
  const { showPlayer, docked, footerVisible, setStarted, setClosedPlayer } =
    usePlayerVisibility(
      mobile,
      library.playbackTrack,
      autoplay,
      library.hasSession,
      detailsOpen ? library.selected : null,
    );
  const openPlayer = () => openTrackPage("player");
  const player =
    footerVisible &&
    (mobile ? (
      <MiniPlayback
        library={library}
        onDismiss={destination ? undefined : () => setClosedPlayer(autoplay)}
        onTrack={openPlayer}
      />
    ) : (
      <Player
        library={library}
        desktop={{
          onTrack: openPlayingTrack,
          onQueueSelect: playbackActions.playFromQueue,
          onPerson: selectPerson,
        }}
      />
    ));
  const settingsContent: Partial<Record<View, ReactNode>> = {
    security: <Security />,
    appearance: <Appearance {...wakeLock} />,
    discovery: (
      <MobilePanel>
        <Discovery />
      </MobilePanel>
    ),
    connections: <Connections />,
    grouping: <Grouping />,
    activity: <Activity onConnections={() => navigate("connections")} />,
  };
  function pendingSetup() {
    return (
      view === "dig" &&
      (setup.isPending ||
        (setup.isFetching && setup.data?.setup?.needed && !setupSkipped))
    );
  }
  function revealProgress() {
    if (detailRef.current?.isCollapsed()) {
      panels.stop();
      toggleDetail();
    }
  }
  const renderScreen = () => (
    <div key={view} className="screen-content">
      {listening ? (
        <TrackList
          library={library}
          reviewed={view === "reviewed"}
          onPlay={playTrack}
          onStartDig={openDig}
          onOpen={(track) => {
            if (mobile) openTrackPage("details", track.track_id);
            else replaceDetailTrack(track.track_id);
          }}
          onPerson={(id) => selectPerson(id)}
        />
      ) : (
        <div id="workspace" data-view={view}>
          <Suspense fallback={<PageWait text="Loading page…" />}>
            {view === "settings" ? (
              <SettingsIndex
                navigate={navigate}
                options={settingsViews.map(
                  (target) => [target, viewTitles[target]] as const,
                )}
              />
            ) : pendingSetup() ? (
              <PageWait text="Checking your setup…" />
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
                onHistorySelect={revealProgress}
                onPresetConsumed={() => setPreset(undefined)}
              />
            ) : view === "downloads" ? (
              <Downloads
                visit={downloadVisit}
                onJobSelect={revealProgress}
                onPanelHidden={setSidePanelHidden}
                onConnections={() => navigate("connections")}
                onPerson={selectPerson}
                select={inspectTrack}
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
            ) : (
              settingsContent[view]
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
    <div className="player-slot" data-open={footerVisible || playerLoading}>
      <div className="player-clip">
        <footer
          ref={playerFooter}
          style={
            mobile && sheet
              ? { height: obscuredPlayerHeight.current }
              : undefined
          }
          className={`player ${mobile && sheet ? "player-obscured" : ""}`}
          inert={!library.playbackTrack || (mobile && sheet)}
        >
          {!(mobile && sheet) &&
            (player ||
              (mobile && playerLoading ? (
                <MobilePanel className="mobile-mini" aria-hidden="true">
                  <div className="mini-identity">
                    <Skeleton className="player-cover size-11 shrink-0 rounded-md" />
                    <span className="mini-text space-y-1">
                      <Skeleton className="h-4 w-32 max-w-full" />
                      <Skeleton className="h-3 w-20 max-w-full" />
                    </span>
                  </div>
                  <Skeleton className="size-11 rounded-full" />
                </MobilePanel>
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
      ref={mainRef}
      onTouchStart={pull.onTouchStart}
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
      {pull.indicator}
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
    <WorkspacePanel openTrack={inspectTrack}>{renderMain()}</WorkspacePanel>
  );
  const content = (
    <div className="content-column">
      {mobile ? (
        <PhoneListening
          container={mobileBody}
          library={library}
          navigation={playerNavigation}
          docked={docked}
          actions={playbackActions}
          selectPerson={selectPerson}
          inspectTrack={inspectTrack}
          openPlayer={openPlayer}
          openPlayingTrack={openPlayingTrack}
        >
          {workspace}
        </PhoneListening>
      ) : (
        workspace
      )}
      {mobile && playerPanel}
    </div>
  );
  // A desktop percentage can fall below the collapse threshold on tablet mount.
  function defaultInspectorLayout() {
    if (
      compactDesktop ||
      inspectorMode !== "listen" ||
      initialWidth !== undefined
    )
      return undefined;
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
      defaultSize={defaultInspectorWidth}
      minSize={256}
      maxSize={520}
      collapsible={!pinned}
      collapsedSize={48}
    >
      {pinned ? (
        <aside id="inspector" aria-label="Play queue" ref={setQueueTarget} />
      ) : (
        <aside id="inspector" className={detailCollapsed ? "collapsed" : ""}>
          <div className="inspector-heading">
            <Button
              id="toggle-detail"
              variant="ghost"
              size="icon"
              aria-label={`${detailCollapsed ? "Expand" : "Collapse"} ${view === "downloads" ? "downloads" : view === "dig" ? "dig" : "player"} sidebar`}
              aria-expanded={!detailCollapsed}
              onClick={() => {
                panels.stop();
                toggleDetail();
              }}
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
      )}
    </ResizablePanel>
  );
  const renderDesktopLayout = () => (
    <div className="desktop-body">
      <ResizablePanelGroup
        elementRef={panels.group}
        orientation="horizontal"
        className="shell"
        defaultLayout={layout.defaultLayout ?? initialLayout}
        onLayoutChanged={
          compactNav
            ? undefined
            : (value, meta) => {
                layout.onLayoutChanged(value, meta);
                if (meta.isUserInteraction) {
                  const width = navRef.current?.getSize().inPixels;
                  if (width && width > 100) setNavWidth(Math.round(width));
                }
              }
        }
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
          defaultSize={initialNav.current}
          minSize={208}
          maxSize={360}
          collapsedSize={64}
          collapsible
          onResize={(size) => {
            if (
              !adapting.current &&
              !window.matchMedia(compactNavQuery).matches &&
              window.innerWidth > 850
            )
              wideNav.current = size.inPixels;
            setNavCollapsed(size.inPixels < 100);
          }}
        >
          {renderNavigation()}
        </ResizablePanel>
        <ResizableHandle id="resize-nav" aria-label="Library width" />
        {/* The expanded minimums have to fit together even when a panel
            starts collapsed, otherwise the resizer scales both rails. */}
        <ResizablePanel id="workspace-panel" minSize={616}>
          <div className="content-column">
            <ScreenTransition>
              <ResizablePanelGroup
                id="workspace-layout"
                elementRef={inspectorPanels.group}
                className="workspace-panels"
                orientation="horizontal"
                defaultLayout={defaultInspectorLayout()}
                onLayoutChange={rememberWidth.onChange}
                onLayoutChanged={rememberWidth.onCommit}
                onPointerDownCapture={inspectorPanels.stop}
                onKeyDownCapture={inspectorPanels.stop}
              >
                <ResizablePanel id="content" minSize={352}>
                  {content}
                </ResizablePanel>
                {hasInspector && (
                  <>
                    <ResizableHandle
                      id="resize-detail"
                      aria-label={
                        pinned
                          ? "Queue width"
                          : view === "dig"
                            ? "Dig panel width"
                            : "Player width"
                      }
                    />
                    {renderInspectorPanel()}
                  </>
                )}
              </ResizablePanelGroup>
            </ScreenTransition>
            <QueueDock value={queueDock}>{playerPanel}</QueueDock>
          </div>
        </ResizablePanel>
      </ResizablePanelGroup>
    </div>
  );
  return (
    <PlaybackProvider
      keepAwake={wakeLock.keepAwake}
      showCurrent={mobile && showPlayer}
      onArtworkPlay={mobile ? openPlayer : undefined}
      onStarted={() => {
        setStarted(true);
        setClosedPlayer(null);
      }}
      track={library.playbackTrack}
      onPrevious={selectPlaybackTrack}
      previousInQueue={previousInQueue}
      nextTrack={nextTrack}
      followingTrack={followingTrack}
      continuation={continuation}
      autoplay={autoplay}
      onAdvance={advancePlayback}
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
        <Sheet
          open={detailSheet}
          onOpenChange={(open) => {
            if (!open) closePlayerPage();
          }}
        >
          <SheetContent
            className="track-detail-sheet gap-0 bg-card"
            aria-describedby={undefined}
            onOpenAutoFocus={(event) => {
              event.preventDefault();
              if (event.target instanceof HTMLElement) event.target.focus();
            }}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              returnFocus.current?.focus({ preventScroll: true });
            }}
          >
            <SheetTitle className="sr-only">Track details</SheetTitle>
            <ScrollArea
              className="inspector-scroll min-h-0 flex-1"
              viewportClassName="inspector-body"
            >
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
            </ScrollArea>
          </SheetContent>
        </Sheet>
        {mobile ? (
          <SettingsNavigation value={{ open: openSettings, active: settings }}>
            <ScreenTransition playerDirection={playerNavigation.direction}>
              <div className="mobile-body" ref={setMobileBody}>
                {content}
                <div className="mobile-tabs">
                  <div>{renderNavigation()}</div>
                </div>
              </div>
            </ScreenTransition>
          </SettingsNavigation>
        ) : (
          renderDesktopLayout()
        )}
      </div>
    </PlaybackProvider>
  );
}
function PageWait({ text }: { text: string }) {
  return (
    <span
      data-page-loading=""
      className="sr-only"
      role="status"
      aria-label={text}
    >
      {text}
    </span>
  );
}

function Application() {
  const { view, person, navigate, backFromPerson } = useRoute();
  const [preset, setPreset] = useState<string[]>();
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
  const { resolvedTheme } = useTheme();
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = resolvedTheme || "dark";
    // next-themes applies the root class in its own effect after this one.
    const frame = requestAnimationFrame(() => {
      const colour = getComputedStyle(root)
        .getPropertyValue("--background")
        .trim();
      document
        .querySelector('meta[name="theme-color"]')
        ?.setAttribute("content", colour);
    });
    return () => cancelAnimationFrame(frame);
  }, [resolvedTheme]);
  return (
    <HighlightProvider>
      <ExitConfirmation />
      <OwnerBoundary>
        <TooltipProvider>
          <Application />
        </TooltipProvider>
      </OwnerBoundary>
    </HighlightProvider>
  );
}

function useQueueDock(view: View, listening: boolean, track: Track | null) {
  const [queuePinned, setQueuePinned] = useState(
    () => readStorage("crate-digger-queue-pinned") === "true",
  );
  const [queueTarget, setQueueTarget] = useState<HTMLElement | null>(null);
  const canPin =
    useMedia("(min-width: 1101px)") && (listening || view === "people");
  const pinned = canPin && queuePinned && !!track;
  function setPinned(pin: boolean) {
    setQueuePinned(pin);
    writeStorage("crate-digger-queue-pinned", String(pin));
    requestAnimationFrame(() => {
      document
        .querySelector<HTMLElement>(
          pin
            ? "#inspector .queue-unpin"
            : "footer [data-sidebar-trigger=play-queue]",
        )
        ?.focus({ preventScroll: true });
    });
  }
  return {
    pinned,
    setQueueTarget,
    queueDock: canPin ? { pinned, target: queueTarget, setPinned } : null,
  };
}

// The same resizable panel stays mounted across workflows. Only persist
// intentional changes, never the constrained result of a window resize.
function useInspectorWidth({
  view,
  mobile,
  pinned,
  listening,
  show,
  compact,
}: {
  view: View;
  mobile: boolean;
  pinned: boolean;
  listening: boolean;
  show: boolean;
  compact: boolean;
}) {
  const hasInspector = !mobile && (pinned || show);
  const inspectorMode = pinned ? "queue" : listening ? "listen" : view;
  const mode = hasInspector ? inspectorMode : null;
  const detailRef = usePanelRef();
  const inspectorPanels = usePanelMotion();
  const narrow = useMedia("(max-width: 959px)");
  // Keep navigation and the player stationary when the queue replaces details.
  // Budget for the widest saved pane, even on screens where it is hidden.
  const [widths, setWidths] = useState<Record<string, number>>(() =>
    Object.fromEntries(
      ["listen", "dig", "downloads", "queue"].map((key) => {
        const width = Number(
          readStorage(`crate-digger-inspector-${key}-width`),
        );
        return [key, width >= 256 && width <= 520 ? width : 0];
      }),
    ),
  );
  const initialWidth = useMemo(() => {
    if (compact) return narrow && mode === "listen" ? 48 : 288;
    const saved = Number(readStorage(`crate-digger-inspector-${mode}-width`));
    if ((saved === 48 && mode !== "queue") || (saved >= 256 && saved <= 520))
      return saved;
    if (mode !== "listen") return defaultInspectorWidth;
    if (readStorage("crate-digger-detail-collapsed") === "true") return 48;
    return undefined;
  }, [compact, mode, narrow]);
  const [detailCollapsed, setDetailCollapsed] = useState(initialWidth === 48);
  const manual = useRef(false);
  const initialMode = useRef(mode);
  useLayoutEffect(() => {
    const first = mode === initialMode.current;
    initialMode.current = null;
    if (!mode || (first && initialWidth === undefined)) return;
    manual.current = false;
    // Registration of a newly added inspector completes with the group's
    // layout. Wait for that commit before calling its imperative API.
    const frame = requestAnimationFrame(() => {
      detailRef.current?.resize(initialWidth ?? 320);
    });
    return () => cancelAnimationFrame(frame);
  }, [mode, detailRef, initialWidth]);

  const toggleDetail = () => {
    manual.current = true;
    inspectorPanels.toggle(detailRef.current);
  };
  const rememberWidth = {
    onChange: (value: Record<string, number>) => {
      if ("inspector-panel" in value)
        setDetailCollapsed(!!detailRef.current?.isCollapsed());
    },
    onCommit: (
      value: Record<string, number>,
      meta: { isUserInteraction: boolean },
    ) => {
      const group = inspectorPanels.group.current;
      const percentage = value["inspector-panel"];
      if (!group || !percentage || !mode) return;
      const width = Math.round(
        ((group.clientWidth -
          (group.querySelector("#resize-detail")?.clientWidth ?? 0)) *
          percentage) /
          100,
      );
      setDetailCollapsed(width < 100);
      if (!compact && (manual.current || meta.isUserInteraction)) {
        writeStorage(`crate-digger-inspector-${mode}-width`, String(width));
        setWidths((previous) => ({ ...previous, [mode]: width }));
      }
      manual.current = false;
    },
  };
  return {
    hasInspector,
    inspectorMode,
    detailRef,
    detailCollapsed,
    inspectorPanels,
    inspectorWidth: Math.max(...Object.values(widths)),
    initialWidth,
    toggleDetail,
    rememberWidth,
  };
}

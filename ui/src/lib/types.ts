export type Verdict = "up" | "down" | "dismiss";
export type Role = "dj" | "producer" | "remixer";
export type View =
  | "settings"
  | "security"
  | "appearance"
  | "downloads"
  | "dig"
  | "queue"
  | "reviewed"
  | "people"
  | "discovery"
  | "connections"
  | "grouping"
  | "activity";
export interface PortraitCrop {
  aspect: number;
  region: [number, number, number, number];
  faces: number;
}
export interface Artwork {
  crop?: PortraitCrop | null;
  biography?: string;
  biography_source?: string;
  provider_label?: string;
  provider?: string;
  url?: string;
  external_id?: string;
  profile_url?: string;
}
export type AffinityRole = "producer" | "selector";
export interface Affinities {
  person_id: number;
  name: string;
  roles: Record<
    AffinityRole,
    { value: number; automatic: number; adjustment: number }
  >;
  display_roles?: Affinities["roles"];
  collection_song_count: number;
  average_plays_per_song: number | null;
  applied: boolean;
}
export interface Person {
  artwork_retry_at?: string;
  provider?: string;
  external_id?: string;
  genre_tags?: string[];
  affinities?: Affinities;
  biography_pending?: boolean;
  name: string;
  person_id?: number;
  role?: Role;
  artwork?: Artwork[];
  profile_url?: string;
  provider_label?: string;
  preference?: string | null;
  preference_scope?: string;
  owned_tracks?: number;
  collection_tracks?: number;
  owned_productions?: number;
  owned_remixes?: number;
  liked_tracks?: number;
  skipped_tracks?: number;
  disliked_tracks?: number;
  tracklists?: number;
  search_waits?: { source: string; until: string }[];
}
export interface Link {
  provider: string;
  label?: string;
  url?: string;
  artwork_url?: string;
  embed_url?: string;
  playback_mode?: "full" | "preview" | null;
  fallback_artwork?: { provider: string; label: string; url: string }[];
}
export interface Appearance {
  title: string;
  kind?: string;
  event?: string;
  url?: string;
  recorded_at?: string;
  curators?: string[];
  curator_people?: Person[];
}
interface Facts {
  last_seen?: string;
  latest_set?: string;
  latest_sets?: string[];
  sets?: number;
  djs?: string[];
  dj_people?: Person[];
  credits?: (Omit<Person, "role"> & { role: string })[];
  links?: Link[];
  signals?: {
    source?: string;
    name?: string;
    value: number | null;
    label: string;
  }[];
  co_played_owned?: string[];
  genres?: string[];
  charts?: string[];
}
export interface Track {
  artwork_retry_at?: string;
  primary_genre?: {
    id: number;
    label: string;
    basis: string;
    status?: string;
  } | null;
  model_fit?: number | null;
  owned?: boolean;
  date_added?: string | null;
  last_played?: string | null;
  bpm?: number | null;
  musical_key?: string | null;
  genre?: string | null;
  rating?: number | null;
  play_count?: number | null;
  track_id: number;
  title: string;
  artist: string;
  verdict?: Verdict | null;
  review?: Verdict | null;
  reviewed_at?: string | null;
  recommended_at?: string | null;
  facts?: Facts;
  links?: Link[];
  appearances?: Appearance[];
  related_tracks?: Track[];
}
export interface Assessment {
  ready: number;
  withheld: number;
  judge_enabled: boolean;
  not_recommended?: number;
  recommended?: number;
  status?: string;
  current?: number;
  retained?: number;
  deferred?: number;
  refresh?: {
    new?: number;
    existing?: number;
    limit?: number;
    requested?: number;
    refreshed: number;
    failed: number;
  };
}
export interface Page<T> {
  items: T[];
  total: number;
  limit?: number;
  offset?: number;
}
export interface Queue extends Page<Track> {
  order_key?: string;
  notes?: string[];
  presentation_id?: string;
  assessment?: Assessment;
  spend?: { errors?: number; unavailable?: boolean };
}
export interface PersonProfile extends Omit<Person, "tracklists"> {
  role: Role;
  tracks?: number;
  last_played?: string | null;
  last_played_track?: Pick<Track, "track_id" | "artist" | "title"> | null;
  tracklists: Page<Appearance>;
  recommendations: Page<Track> | null;
  collection: Page<Track>;
}
export interface HistoryPerson extends Person {
  checked_at?: string;
  completed_at?: string;
  waiting_until?: string;
  sets?: Appearance[] | null;
  set_count?: number;
  recommendations?: Track[] | null;
}
export interface DigSelector extends Person {
  person_id: number;
  manual: boolean;
  included: boolean;
  in_batch?: boolean;
  removed: boolean;
  status:
    | "queued"
    | "preparing"
    | "ready"
    | "empty"
    | "failed"
    | "blocked"
    | "deferred";
  error?: string | null;
  verdict?: Verdict | null;
  sets: (Appearance & { url: string; tracks: number })[];
}
export interface PreparedDig {
  source: string;
  created_at?: string | null;
  verification_url?: string | null;
  sources: { name: string; label: string }[];
  exists: boolean;
  imported?: boolean;
  locked?: boolean;
  pending?: boolean;
  busy?: boolean;
  selectors: DigSelector[];
  set_count?: number;
  selector_count?: number;
  target_count?: number;
  can_start?: boolean;
}
export type SettingValue = string | number | boolean;
export type Settings = Record<string, SettingValue>;
export interface ConnectionField {
  directory?: boolean;
  key: string;
  label: string;
  help?: string;
  type:
    | "text"
    | "password"
    | "boolean"
    | "integer"
    | "number"
    | "select"
    | "choice";
  options?: [number, string][];
  value: SettingValue;
  configured?: boolean;
  readonly?: boolean;
  minimum?: number;
  maximum?: number;
  choices?: string[];
}
export interface Integration {
  managed_by_host?: boolean;
  kind: string;
  name: string;
  label: string;
  description?: string;
  check_description?: string;
  enabled: boolean;
  capabilities?: string[];
  fields?: ConnectionField[];
  hints?: string[];
  login_label?: string;
  login_browser?: boolean;
  connection?: {
    connected?: boolean;
    checked_at?: number;
    features?: { label: string; status: string; detail?: string }[];
  };
}
export interface Check {
  status: "done" | "failed";
  message: string;
}
export interface RunStage {
  id: string;
  name: string;
  status: "pending" | "running" | "done" | "failed" | "blocked" | "skipped";
  started_at?: string;
  finished_at?: string;
  started_elapsed?: number;
  finished_elapsed?: number;
  done?: number;
  total?: number;
  unit?: string;
  scope?: string;
  detail?: string;
  genre?: string;
  activity?: {
    sequence: number;
    elapsed: number;
    event: string;
    scope?: string | null;
    detail: string;
  }[];
  activity_count?: number;
  tracks?: number;
  sets?: number;
  withheld?: number;
  retained?: number;
  deferred?: number;
  track_links?: number;
  track_images?: number;
  artist_images?: number;
  assigned?: number;
  pending?: number;
  resolved_locally?: number;
  model_cached?: number;
  model_fresh?: number;
  model_failed?: number;
  refresh?: Assessment["refresh"];
  warning?: string;
  error?: string;
}
interface RunEvent {
  sequence?: number;
  elapsed?: number;
  line?: string;
  event?: string;
  message?: string;
  recorded_at?: string;
  stage_id?: string;
}
interface LookupReport {
  label?: string;
  checked?: number;
  skipped?: number;
  matched?: number;
  missed?: number;
  failed?: number;
  deferred?: number;
  outcomes?: {
    track_id: number;
    outcome: string;
    error?: string;
    preserved_link?: boolean;
  }[];
}
export interface ProviderReport {
  track_links?: number;
  track_images?: number;
  artist_images?: number;
  budget?: number;
  used?: number;
  tracks?: LookupReport;
  people?: LookupReport;
  covers?: LookupReport;
  biographies?: LookupReport;
  genres?: LookupReport;
  error?: string;
}
export interface Run {
  id: number;
  kind: string;
  status: "running" | "done" | "failed" | "blocked";
  params?: Record<string, unknown>;
  started_at?: string;
  finished_at?: string;
  progress?: {
    version: 1;
    sequence: number;
    state: "queued" | "running" | "done" | "failed" | "blocked";
    stages: RunStage[];
  } | null;
  error?: string;
  events_truncated?: boolean;
  event_history?: "complete" | "partial" | "expired" | "unavailable";
  events?: RunEvent[];
  result?: {
    download?: import("@/features/downloads-state").DownloadJob;
    name?: string;
    label?: string;
    kind?: string;
    cancelled?: boolean;
    cancel_requested?: boolean;
    login_committed?: boolean;
    logged_in?: boolean;
    items?: Pick<Track, "track_id" | "primary_genre">[];
    status?: string;
    error?: string;
    message?: string;
    queue?: Partial<Queue>;
    recommendations?: Track[];
    ranking_skipped?: string;
    crate_skipped?: string;
    enrichment?: {
      providers?: Record<string, ProviderReport>;
      failed?: number;
      deferred?: number;
      used?: number;
      completed?: number;
    };
  };
}

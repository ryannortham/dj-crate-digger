export type Verdict = "up" | "down" | "dismiss";
export type Role = "dj" | "producer" | "remixer";
export type View =
  | "dig"
  | "queue"
  | "reviewed"
  | "people"
  | "discovery"
  | "connections"
  | "activity"
  | "shortcuts";
export interface Artwork {
  biography?: string;
  biography_source?: string;
  provider_label?: string;
  provider?: string;
  url?: string;
  external_id?: string;
  profile_url?: string;
}
export interface Person {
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
  tracklists?: number;
  search_waits?: { source: string; until: string }[];
}
export interface Link {
  provider: string;
  label?: string;
  url?: string;
  artwork_url?: string;
  embed_url?: string;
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
export interface Facts {
  last_seen?: string;
  latest_set?: string;
  latest_sets?: string[];
  sets?: number;
  djs?: string[];
  dj_people?: Person[];
  credits?: (Omit<Person, "role"> & { role: string })[];
  links?: Link[];
  signals?: { value: number | null; label: string }[];
  co_played_owned?: string[];
  genres?: string[];
  charts?: string[];
}
export interface Track {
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
}
export interface Assessment {
  ready: number;
  withheld: number;
  judge_enabled: boolean;
  not_recommended?: number;
  recommended?: number;
  status?: string;
}
export interface Page<T> {
  items: T[];
  total: number;
  limit?: number;
  offset?: number;
}
export interface Queue extends Page<Track> {
  notes?: string[];
  presentation_id?: string;
  assessment?: Assessment;
  spend?: { errors?: number; unavailable?: boolean };
}
export interface PersonProfile extends Omit<Person, "tracklists"> {
  tracklists: Page<Appearance>;
  recommendations: Page<Track>;
  collection: Page<Track>;
}
export interface HistoryPerson extends Person {
  checked_at?: string;
  waiting_until?: string;
  sets?: Appearance[] | null;
  set_count?: number;
  recommendations?: Track[] | null;
}
export interface SourcePlan {
  label?: string;
  can_search_people?: boolean;
  plan: Person[];
  stop_after?: number;
}
export interface Plan {
  sources: Record<string, SourcePlan>;
}
export interface DigSelector extends Person {
  person_id: number;
  manual: boolean;
  included: boolean;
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
  sources: { name: string; label: string }[];
  exists: boolean;
  imported?: boolean;
  locked?: boolean;
  pending?: boolean;
  busy?: boolean;
  selectors: DigSelector[];
  set_count?: number;
  selector_count?: number;
  can_start?: boolean;
}
export type SettingValue = string | number | boolean;
export type Settings = Record<string, SettingValue>;
export interface ConnectionField {
  key: string;
  label: string;
  help?: string;
  type: "text" | "password" | "boolean" | "integer" | "number" | "select";
  value: SettingValue;
  configured?: boolean;
  readonly?: boolean;
  minimum?: number;
  maximum?: number;
  choices?: string[];
}
export interface Integration {
  kind: string;
  name: string;
  label: string;
  description?: string;
  check_description?: string;
  enabled: boolean;
  capabilities?: string[];
  fields?: ConnectionField[];
  hints?: string[];
}
export interface Check {
  status: "done" | "failed";
  message: string;
}
export interface Run {
  id: number;
  kind: string;
  status: "running" | "done" | "failed" | "blocked";
  params?: Record<string, unknown>;
  started_at?: string;
  error?: string;
  events_truncated?: boolean;
  events?: {
    line?: string;
    event?: string;
    message?: string;
    recorded_at?: string;
  }[];
  result?: {
    error?: string;
    message?: string;
    queue?: Partial<Queue>;
    ranking_skipped?: string;
    crate_skipped?: string;
    enrichment?: {
      failed?: number;
      deferred?: number;
      used?: number;
      completed?: number;
    };
  };
}
export interface Status {
  next_steps?: string[];
  judge?: { enabled: boolean; ready: boolean };
}
export interface Preference {
  name: string;
  role: Role;
  preference: string;
  scope?: string;
}

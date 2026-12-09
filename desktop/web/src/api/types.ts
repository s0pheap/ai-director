// Shapes of the desktop server's JSON (desktop/server.py, settings_routes.py, board_routes.py).
// Captured from the running app; keep in sync when a route changes.

// ---------------------------------------------------------------- app + projects
export interface AuthStatus {
  loggedIn: boolean | null;
  authMethod?: string | null;
  message?: string | null;
}

export interface AppSettings {
  model: string;
  timeout_min: number;
  stall_min: number;
  stall_tool_min: number;
  person_wait_min: number;
  checkpoint_wait_min: number;
  approvals: "ask" | "auto" | "full";   // how command approvals work (desktop/approvals.auto_allows)
}

export interface Status {
  auth: AuthStatus;
  app: AppSettings;
}

/** Worker state of a project's current turn. null = idle. */
export type Busy = null | "queued" | "preparing" | "running";

/** GET /api/projects: chat sessions and project folders. */
export interface ProjectEntry {
  id: string;
  busy: Busy;
  has_session: boolean;
  pending: number;
  has_files: boolean;
}

export type StageStatus = "pending" | "in_progress" | "awaiting_human" | "completed" | "failed" | "unknown" | string;

/** GET /api/board: one summary per project folder (Backlot's summarize_project). */
export interface BoardSummary {
  project_id: string;
  title: string;
  series: string | null;
  pipeline_type: string;
  has_pipeline_state: boolean;
  poster: string | null; // a path inside the project: use thumbUrl()
  live: boolean;
  last_activity: number;
  active_stage: string | null;
  awaiting_human: boolean;
  stage_states: { name: string; status: StageStatus }[];
  completed_count: number;
  render_count: number;
  scene_count: number;
}

/** GET /api/projects/{id}/state */
export interface ProjectState {
  id: string;
  busy: Busy;
  meta: { session_id?: string; started?: number; cost_total?: number; [k: string]: unknown };
}

// ---------------------------------------------------------------- chat events
interface EventBase {
  n: number; // position in the log: pass the largest seen as ?after=
  t: number; // unix seconds
  turn?: string;
}
export interface PickedLook {
  kind: LookKind;
  id: string;
  name: string;
}
export type ChatEvent = EventBase &
  (
    | { kind: "user"; text: string; look?: PickedLook; attachments?: string[] }
    | { kind: "text"; text: string; sub?: boolean }
    | { kind: "tool"; id: string; name: string; input: unknown; sub?: boolean }
    | { kind: "tool_result"; id: string; is_error: boolean; text: string }
    | {
        kind: "status";
        status: TurnStatus;
        cost_usd?: number;
        error?: string;
      }
    | { kind: "session"; session_id: string; model: string; mcp: Record<string, string>; tools: number; api_key_source: string }
    | { kind: "result"; subtype: string; is_error: boolean; text: string; total_cost_usd?: number; num_turns?: number }
    | { kind: "notice"; subtype?: string; text: string }
    | { kind: "raw"; text: string }
  );

export type TurnStatus =
  | "queued" | "preparing" | "running" | "done" | "failed" | "cancelled" | "stalled"
  | "timed_out" | "over_budget" | "interrupted" | "rate_limited";

// ---------------------------------------------------------------- cards (GET /api/projects/{id}/pending)
export interface QuestionCard {
  id: string;
  kind: "question";
  created: number;
  question: string;
  context?: string;
  options?: { label: string; description?: string }[];
}
export interface PermissionCard {
  id: string;
  kind: "permission";
  created: number;
  tool_name: string;
  input: unknown;
  card: {
    title: string; // headline set by the app from the risk, not by the agent
    why?: string; // the agent's own reason
    what?: string; // the command / call, cut to fit
    cut?: boolean;
    risk?: string | null;
    can_always: boolean;
    always_covers?: string;
    paid?: boolean;
    cost_estimate_usd?: number | null;
    cost_note?: string | null;
  };
}
export interface CheckpointCard {
  id: string;
  kind: "checkpoint";
  created: number;
  stage: string;
  summary: string;
  decisions?: string[];
  artifacts?: string[]; // paths inside the project
  cost_estimate_usd?: number | null;
}
export type PendingCard = QuestionCard | PermissionCard | CheckpointCard;

/** POST /api/projects/{id}/attachments: a file saved in the project's inputs/ for the next message. */
export interface Attachment {
  path: string; // "inputs/<name>", sent back with the message
  name: string;
  size: number;
  text: boolean; // slides / Word: their text was written next to them for the agent
}

export type CardAnswer =
  | { text: string } // question: 1-2000 chars
  | { decision: "allow" | "always" | "deny"; notes?: string } // permission ("always" only if can_always)
  | { status: "approved" | "approved_with_changes" | "changes_requested" | "rejected"; notes?: string }; // checkpoint (notes required unless approved)

// ---------------------------------------------------------------- board (GET /api/projects/{id}/board)
export interface StageEntry {
  name: string;
  gated: boolean;
  produces: string[];
  status: StageStatus;
  timestamp: string | null;
  review: unknown;
  cost_snapshot: CostSnapshot | null;
  error: unknown;
  human_approved: boolean | null;
  partial_progress: unknown;
  versions: number;
  history_entries?: { status: string; timestamp: string | null }[];
  undeclared?: boolean;
  stalled?: boolean;
  stalled_minutes?: number;
}
export interface CostSnapshot {
  total_spent_usd?: number;
  budget_usd?: number;
  by_provider?: Record<string, number>;
  by_stage?: Record<string, number>;
  [k: string]: unknown;
}
export interface Asset {
  id: string | null;
  type: string; // image | video | audio | animation | ...
  scene_id: string | null;
  path: string; // inside the project when exists
  exists: boolean;
  renderable: boolean; // an image or video file the page can show
  prompt?: string | null;
  model?: string | null;
  source_tool?: string | null;
  provider?: string | null;
  cost_usd?: number | null;
  quality_score?: number | null;
  duration_seconds?: number | null;
  resolution?: string | null;
}
export interface SceneCard {
  id: string;
  type: string | null;
  description: string | null;
  start_seconds: number | null;
  end_seconds: number | null;
  duration_seconds: number | null;
  hero_moment: boolean;
  shot_language?: unknown;
  shot_intent?: string | null;
  framing?: string | null;
  movement?: string | null;
  narration: string | null;
  section_label: string | null;
  required_assets: unknown[];
  visual: Asset | null;
  takes: Asset[];
  audio: Asset[];
  generating: boolean;
  generating_tool: string | null;
}
export interface Board {
  project_id: string;
  title: string;
  pipeline: { pipeline_type: string; stages: { name: string; gated: boolean; produces: string[] }[]; known: boolean };
  style_playbook: string | null;
  series: string | null;
  created_at: string | null;
  has_marker: boolean;
  has_pipeline_state: boolean;
  stages: StageEntry[];
  /** Parsed artifact JSON by name: script, scene_plan, asset_manifest, brief, ... (shapes vary by pipeline) */
  artifacts: Record<string, any>;
  storyboard: { scenes: SceneCard[]; total_duration_seconds: number | null; style_playbook: string | null } | null;
  media: {
    renders: { path: string; size: number; mtime: number; at_root?: boolean }[];
    snapshots: { path: string }[];
    music: { path: string; at_root?: boolean }[];
  };
  events: { ts?: number; tool?: string; event?: string; [k: string]: unknown }[];
  cost: CostSnapshot | null;
  last_activity: number;
  live: boolean;
  poster: string | null;
}

// ---------------------------------------------------------------- timeline (GET /api/projects/{id}/timeline)
export interface TimelineScene {
  id: string;
  start: number;
  end: number;
  title: string;
  description: string | null;
  narration: string | null;
  framing: string | null;
  movement: string | null;
  visual: string | null; // the scene's own picture or clip
  words: string | null; // what is said: the captions during the scene, else its narration
}
export interface CaptionTrack {
  path: string | null; // null: made from the script's times
  name: string;
  items: { start: number; end: number; text: string }[];
}
export interface SoundClip {
  path: string;
  start: number;
  end: number;
  v: number; // changes when the file does
}
export interface Timeline {
  title: string;
  render: { path: string; duration: number | null; v: number } | null; // the video the timeline describes
  renders: string[];
  duration: number; // seconds shown: the video, or the plan when that runs longer
  source: "edit" | "plan" | null; // where the scene times come from
  matches: boolean; // the scene times add up to the video's length
  planned: number | null; // the scene plan's length
  scenes: TimelineScene[];
  captions: CaptionTrack[];
  voice: SoundClip[];
  music: SoundClip[];
}
/** One entry of a scene draft: a scene of the timeline (`from`: its place there) or a new one, and only what is different. */
export interface DraftScene {
  from: number | null;
  words?: string;
  seconds?: number;
  note?: string;
  removed?: boolean;
}
/** GET /api/projects/{id}/scene-draft: changes made in the Timeline tab and not sent yet. */
export interface SceneDraft {
  render: string | null; // the video they were made on
  state: "here" | "other" | "stale"; // for the video asked for / for another one / the scenes are different by now
  scenes: DraftScene[]; // every scene, in the new order
  moved: number[]; // `from` of the scenes that changed place
  count: number; // changes
  message: string; // exactly what the agent gets
  problem: string | null; // why it can't be sent yet
  saved: number;
  rev: string; // names this version when sending
}
export type SoundLayer = "voice" | "music" | "other";
/** POST /api/projects/{id}/sound: a video's sound taken apart. `urls.soundLayers` plays the layers (stereo pairs, in this order). */
export interface SoundLayers {
  key: string; // names what was listened to when saving
  from: string; // the video they come from: the original, also when the one shown was made with other volumes
  layers: SoundLayer[];
  audible: SoundLayer[]; // the ones worth a slider; fewer than two: nothing to balance
  table: number[][]; // what the layers and their overlap add to the loudness (sums to 1)
  scale: number; // of the layers in the file
  levels: Partial<Record<SoundLayer, number>>; // dB, what the video shown has now
  min: number;
  max: number;
}
/** GET /api/projects/{id}/peaks: a file's waveform. No sound = an empty list. */
export interface Peaks {
  duration: number | null;
  per_second: number;
  peaks: number[]; // 0-100
}

// ---------------------------------------------------------------- style library (GET /api/library)
export type LookKind = "lemo" | "openmontage" | "youtube" | "reference" | "agent";

export interface LemoStyle {
  id: string; // "lemo:<slug>"
  source: "lemo";
  slug: string;
  name: string;
  category: string | null;
  line: string | null; // one-line description of its demo film
  uses: string[];
  needs: string[];
  film_title: string | null;
  duration_s: number | null;
  frame_s: number | null; // a good poster moment
  poster: boolean; // GET /api/library/lemo/<slug>/poster
  subtitles: boolean;
  film_cached: boolean; // GET /api/library/lemo/<slug>/film plays it
  download: { done: number; total: number | null; error: string | null; finished: boolean } | null;
  credit: string;
}
export interface OpenMontageStyle {
  id: string; // "om:<slug>"
  source: "openmontage";
  slug: string;
  name: string;
  mood: string | null;
  pace: string | null;
  best_for: string | null;
  palette: string[];
}
export interface ChannelVideo {
  id: string; // "yt:<video id>"
  source: "youtube";
  video_id: string;
  title: string;
  description: string;
  published: string;
  channel: string;
  thumb: string; // i.ytimg.com URL
  url: string;
  style?: string | null; // "om:<slug>" | "lemo:<slug>" tag
}
export interface Reference {
  id: string; // "ref-<12 hex>"
  source: "reference";
  kind: "upload" | "youtube";
  name: string;
  added: number;
  saved: boolean;
  size?: number; // upload: GET /api/library/references/<id>/video
  file?: string;
  video_id?: string; // youtube
  url?: string;
}
export interface Library {
  lemo: LemoStyle[];
  lemo_installed: boolean;
  openmontage: OpenMontageStyle[];
  youtube: ChannelVideo[];
  references: Reference[];
  channels: Record<string, { id?: string; synced?: number }>;
  sync: { running: boolean; last: { added: number; errors: string[]; synced: number } | null };
}

// ---------------------------------------------------------------- settings + setup
export interface EnvField {
  key: string;
  default: string;
  help: string;
  kind: "secret" | "path" | "bool" | "url" | "text";
  optional: boolean;
  links: string[];
}
export interface EnvSection {
  title: string;
  help: string;
  fields: EnvField[];
}
export type KeyStatus = { set: false } | { set: true; hint: string } | { set: true; value: string };
export interface AppField {
  name: keyof AppSettings;
  default: unknown;
  kind: "text" | "number" | "bool" | "choice";
  min: number | null;
  max: number | null;
  label: string;
  help: string;
  /** offered as a list; other values still work */
  choices?: { value: string; label: string }[];
}
export interface Settings {
  sections: EnvSection[];
  status: Record<string, KeyStatus>;
  app: AppSettings;
  app_fields: AppField[];
  env_file_exists: boolean;
  stored_count: number;
  voice_clip?: { seconds: number } | null;  // the team voice clip the Lab voice clones
}
export interface KeyCheck {
  ok: boolean;
  detail: string;
  tools: { name: string; available: boolean; reason: string }[];
}
export interface Tools {
  built: number | null;
  building: boolean;
  available: number;
  total: number;
  unlocks: Record<string, { name: string; available: boolean }[]>;
  errors: unknown[];
}
export interface SetupCheck {
  id: string;
  group: "claude" | "engine" | "providers" | "styles";
  label: string;
  ok: boolean;
  detail: string;
  fix: string;
  needed: boolean;
  action: string; // POST /api/setup/run {action}; "" = no one-click fix
  job?: string;   // a background fix for this check that is running or just ran (GET /api/jobs/{job})
}
export interface Setup {
  ready: boolean;
  checks: SetupCheck[];
}

/** One notice on GET /api/stream (Server-Sent Events). */
export type LiveNotice = { type: "hello" } | { type: "files" | "chat" | "cards"; project: string };

// ---------------------------------------------------------------- updates (desktop/update_routes.py)
/** A background fix or update the page follows (GET /api/jobs/{name}). */
export interface Job {
  name: string;
  title: string;
  status: "running" | "done" | "failed";
  steps: string[];
  step: number;        // index of the step it is on; = steps.length when done
  lines: string[];     // the last lines of output
  error: string | null;
  started: number;
  finished: number | null;
}

export interface UpdateStatus {
  version: { ok: true; commit: string; date: string; subject: string; branch: string; local_changes: string[] } | { ok: false; error: string };
  checked: number | null;
  remote: { upstream: string | null; behind: number; ahead: number; changes: string[]; note?: string } | null;
  error: string | null;
  can_update: boolean;
}

/** POST /api/settings/import: what a .env file gave. */
export interface ImportResult {
  ok: true;
  imported: string[];
  unknown: string[];        // names the app has no setting for
  missing_files: string[];  // file paths that don't exist on this PC (skipped)
}

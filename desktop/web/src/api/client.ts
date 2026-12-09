// The one place the page talks to the desktop server. Screens import `api` and never call fetch().
//
// Every write carries the X-OpenMontage header (the server refuses writes without it). With ?mock in
// the URL every call is answered by ./mock.ts instead, so screens can be built and screenshotted
// without a running app or a paid turn.

import type {
  Attachment, Board, BoardSummary, CardAnswer, ChatEvent, KeyCheck, Library, LookKind, PendingCard, ProjectEntry,
  ProjectState, Reference, Settings, Setup, Status, Tools, AppSettings, UpdateStatus, ImportResult, Job, Peaks, Timeline, DraftScene, SceneDraft, SoundLayer, SoundLayers } from "./types";
import { mockFetch } from "./mock";

export const MOCK = typeof location !== "undefined" && new URLSearchParams(location.search).has("mock");

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(method: string, path: string, body?: unknown, raw?: Blob | File): Promise<T> {
  if (MOCK) return mockFetch(method, path, body, raw) as Promise<T>;
  const headers: Record<string, string> = method === "GET" ? {} : { "X-OpenMontage": "1" };
  let payload: BodyInit | undefined;
  if (raw) {
    payload = raw;
    headers["Content-Type"] = "application/octet-stream";
  } else if (body !== undefined) {
    payload = JSON.stringify(body);
    headers["Content-Type"] = "application/json";
  }
  const r = await fetch(path, { method, headers, body: payload });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, (data as { detail?: string }).detail || r.statusText);
  return data as T;
}
const get = <T>(path: string) => call<T>("GET", path);
const post = <T>(path: string, body?: unknown) => call<T>("POST", path, body ?? {});
const enc = encodeURIComponent;

/** URLs for <img>/<video> src (no fetch). In mock mode they point at inline sample pictures. */
export const urls = {
  media: (project: string, path: string) => (MOCK ? mockMedia(path) : `/media/${enc(project)}/${path.split("/").map(enc).join("/")}`),
  thumb: (project: string, path: string, w = 640) =>
    MOCK ? mockMedia(path) : `/thumb/${enc(project)}/${path.split("/").map(enc).join("/")}?w=${w}`,
  /** The same URL with the file's version, so a file made again is not shown from the browser's cache. */
  version: (url: string, v: number) => (url.startsWith("data:") ? url : `${url}${url.includes("?") ? "&" : "?"}v=${v}`),
  /** The picture a video shows at `t` seconds. */
  frame: (project: string, path: string, t: number, w = 320) =>
    MOCK ? mockMedia(`${path}@${t.toFixed(1)}`) : `/thumb/${enc(project)}/${path.split("/").map(enc).join("/")}?w=${w}&t=${t.toFixed(2)}`,
  /** A file to save: the captions or the script of one video. */
  exportFile: (project: string, name: "captions.srt" | "script.md", render?: string | null, path?: string | null) => {
    if (MOCK) return "data:text/plain,(Sample file)";
    const q = new URLSearchParams({ ...(render ? { render } : {}), ...(path ? { path } : {}) }).toString();
    return `/api/projects/${enc(project)}/export/${name}${q ? `?${q}` : ""}`;
  },
  /** The sound that `api.openSound` took apart: every layer in one file, two channels each. */
  soundLayers: (project: string, key: string) => (MOCK ? "data:audio/wav;base64,UklGRg==" : `/api/projects/${enc(project)}/sound/${enc(key)}.wav`),
  lemoPoster: (slug: string) => (MOCK ? mockMedia(`lemo/${slug}.jpg`) : `/api/library/lemo/${enc(slug)}/poster`),
  lemoFilm: (slug: string) => `/api/library/lemo/${enc(slug)}/film`,
  lemoSubtitles: (slug: string) => `/api/library/lemo/${enc(slug)}/subtitles`,
  referenceVideo: (id: string) => `/api/library/references/${enc(id)}/video`,
  youtubeEmbed: (videoId: string) => `https://www.youtube-nocookie.com/embed/${enc(videoId)}?rel=0&modestbranding=1`,
};
function mockMedia(path: string): string {
  // a deterministic gradient per path, as an SVG data URL
  let h = 0;
  for (const c of path) h = (h * 31 + c.charCodeAt(0)) % 360;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 90"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="hsl(${h},55%,58%)"/><stop offset="1" stop-color="hsl(${(h + 40) % 360},45%,18%)"/></linearGradient></defs><rect width="160" height="90" fill="url(#g)"/><circle cx="118" cy="28" r="12" fill="hsl(${(h + 180) % 360},80%,85%)" opacity=".8"/><path d="M0 72 Q40 62 80 70 T160 66 V90 H0z" fill="rgba(0,0,0,.3)"/></svg>`;
  return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
}

export const api = {
  // app
  status: () => get<Status>("/api/status"),
  /** A Windows notification and a flashing taskbar button (the window is in the background). */
  attention: (title: string, text: string) => post<{ ok: boolean }>("/api/window/attention", { title, text }),
  projects: () => get<ProjectEntry[]>("/api/projects"),
  boards: () => get<BoardSummary[]>("/api/board"),

  // one project
  state: (p: string) => get<ProjectState>(`/api/projects/${enc(p)}/state`),
  events: (p: string, after = 0) => get<ChatEvent[]>(`/api/projects/${enc(p)}/events?after=${after}`),
  pending: (p: string) => get<PendingCard[]>(`/api/projects/${enc(p)}/pending`),
  board: (p: string) => get<Board>(`/api/projects/${enc(p)}/board`),
  /** Scenes, captions, voice and music placed in time, for one of the project's videos (default: the newest). */
  timeline: (p: string, render?: string | null) =>
    get<Timeline>(`/api/projects/${enc(p)}/timeline${render ? `?render=${enc(render)}` : ""}`),
  peaks: (p: string, path: string) => get<Peaks>(`/api/projects/${enc(p)}/peaks?path=${enc(path)}`),
  /** Scene changes not sent yet (Timeline tab). `ids` are the scenes the list was made from. */
  sceneDraft: (p: string, render: string | null) =>
    get<{ draft: SceneDraft | null }>(`/api/projects/${enc(p)}/scene-draft${render ? `?render=${enc(render)}` : ""}`),
  saveSceneDraft: (p: string, render: string | null, ids: string[], scenes: DraftScene[]) =>
    call<{ draft: SceneDraft | null }>("PUT", `/api/projects/${enc(p)}/scene-draft`, { render, ids, scenes }),
  clearSceneDraft: (p: string) => call<{ ok: true }>("DELETE", `/api/projects/${enc(p)}/scene-draft`),
  /** Start a turn with the draft's message. Refused when it is not the version `rev` any more, or the agent is busy. */
  sendSceneDraft: (p: string, rev: string) => post<{ ok: true; turn: string }>(`/api/projects/${enc(p)}/scene-draft/send`, { rev }),
  /** Take a video's sound apart, to change how loud the voice, the music and the rest are. Seconds the first time. */
  openSound: (p: string, render: string) => post<SoundLayers>(`/api/projects/${enc(p)}/sound`, { render }),
  /** A new video with these volumes next to the old one. No agent; refused while it works on the project. */
  saveSound: (p: string, render: string, key: string, levels: Partial<Record<SoundLayer, number>>) =>
    post<{ path: string }>(`/api/projects/${enc(p)}/sound/save`, { render, key, levels }),
  /** Start a turn. `look` only on the first message of a production (from Pick a look). */
  send: (p: string, text: string, look?: { kind: LookKind; id?: string; name?: string }, attachments?: string[]) =>
    post<{ ok: true; turn: string }>(`/api/projects/${enc(p)}/send`, {
      text, ...(look ? { look } : {}), ...(attachments?.length ? { attachments } : {}),
    }),
  /** One file for the next message (slides, PDF, Word, text, pictures); send its `path` with the message. */
  attach: (p: string, file: File) =>
    call<Attachment>("POST", `/api/projects/${enc(p)}/attachments?name=${enc(file.name)}`, undefined, file),
  detach: (p: string, path: string) => call<{ ok: true }>("DELETE", `/api/projects/${enc(p)}/attachments?path=${enc(path)}`),
  stop: (p: string) => post<{ stopped: boolean }>(`/api/projects/${enc(p)}/stop`),
  answer: (p: string, cardId: string, answer: CardAnswer) =>
    post<{ ok: true }>(`/api/projects/${enc(p)}/answer/${enc(cardId)}`, answer),
  /** Remove the project from this PC: its files and its chat. Refused (409) while the agent works on it. */
  deleteProject: (p: string) => call<{ ok: true; deleted: string }>("DELETE", `/api/projects/${enc(p)}`),
  /** What "Always allow" answers this project remembers. */
  approvals: (p: string) => get<{ rules: unknown[] }>(`/api/projects/${enc(p)}/approvals`),
  forgetApprovals: (p: string) => call<{ ok: true }>("DELETE", `/api/projects/${enc(p)}/approvals`),

  // style library
  library: () => get<Library>("/api/library"),
  syncLibrary: () => post<Library["sync"]>("/api/library/sync"),
  downloadFilm: (slug: string) => post<unknown>(`/api/library/lemo/${enc(slug)}/film`),
  tagVideo: (videoId: string, style: string | null) => post<{ ok: true }>(`/api/library/youtube/${enc(videoId)}/style`, { style }),
  addYoutubeReference: (url: string, name?: string) => post<Reference>("/api/library/references/youtube", { url, name }),
  uploadReference: (file: File) => call<Reference>("POST", `/api/library/references/upload?name=${enc(file.name)}`, undefined, file),
  updateReference: (id: string, change: { saved?: boolean; remove?: boolean }) =>
    post<{ ok: true }>(`/api/library/references/${enc(id)}`, change),

  // setup + settings
  setup: (fresh = false) => get<Setup>(`/api/setup${fresh ? "?fresh=1" : ""}`),
  runFix: (action: string) => post<{ started: boolean; title: string; note: string; command?: string; job?: string; status?: Job }>("/api/setup/run", { action }),
  job: (name: string) => get<Job>(`/api/jobs/${enc(name)}`),
  settings: () => get<Settings>("/api/settings"),
  saveKeys: (changes: Record<string, string | null>) => post<{ ok: true; status: Settings["status"] }>("/api/settings/keys", { changes }),
  saveApp: (app: Partial<AppSettings>) => post<{ ok: true; app: AppSettings }>("/api/settings/app", app),
  checkKey: (key: string) => post<KeyCheck>("/api/settings/check", { key }),
  importEnv: () => post<ImportResult>("/api/settings/import"),
  importEnvFile: (text: string) => post<ImportResult>("/api/settings/import", { text }),
  uploadVoiceClip: (file: File) => call<{ ok: true; voice_clip: { seconds: number } }>("POST", "/api/settings/voice-clip", undefined, file),
  exportEnv: () => post<{ ok: true; exported: string[]; path: string }>("/api/settings/export"),
  tools: () => get<Tools>("/api/tools"),
  refreshTools: () => post<{ ok: true }>("/api/tools/refresh"),

  // updates: this version, newer ones on GitHub, and updating (the app closes and reopens)
  update: () => get<UpdateStatus>("/api/update"),
  checkUpdate: () => post<UpdateStatus>("/api/update/check"),
  runUpdate: () => post<{ ok: true; note: string }>("/api/update/run"),   // the full update, in a window
  startUpdate: () => post<Job>("/api/update/start"),                      // in the background, no window
  restartApp: () => post<{ ok: true }>("/api/update/restart"),
};

/** A short, readable message for any error thrown by `api`. */
export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return String(e);
}

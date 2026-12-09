// Sample data for ?mock: an in-memory stand-in for every route in client.ts.
// Shapes follow types.ts exactly; the content is invented (except the six OpenMontage playbooks and
// the @OpenMontage video titles, which are real). Writes change this state, so screens can be clicked
// through: answering a card removes it, sending a message gets a reply, saving a key marks it set.

import type {
  Asset, Board, BoardSummary, ChatEvent, Library, PendingCard, ProjectEntry, SceneCard, Settings, Setup,
  StageEntry, Tools, AppSettings, Reference, Job, Peaks, Timeline, DraftScene, SceneDraft,
} from "./types";

const now = Date.now() / 1000;
const STAGES = ["research", "proposal", "script", "scene_plan", "assets", "edit", "compose", "publish"];
const GATED = new Set(["proposal", "script", "scene_plan", "compose"]);

function stages(done: number, awaiting = false): StageEntry[] {
  return STAGES.map((name, i) => ({
    name, gated: GATED.has(name), produces: [name], versions: i < done ? 1 : 0,
    status: i < done ? "completed" : i === done ? (awaiting ? "awaiting_human" : "in_progress") : "pending",
    timestamp: i <= done ? new Date((now - (done - i) * 900) * 1000).toISOString() : null,
    review: null, cost_snapshot: null, error: null, human_approved: i < done && GATED.has(name) ? true : null,
    partial_progress: null,
  }));
}
const asset = (scene: string, type: string, path: string, extra: Partial<Asset> = {}): Asset => ({
  id: `${scene}-${type}`, type, scene_id: scene, path, exists: true, renderable: type !== "audio",
  prompt: null, model: null, source_tool: null, provider: null, cost_usd: null, quality_score: null,
  duration_seconds: null, resolution: type === "audio" ? null : "1920x1080", ...extra,
});
function scene(id: string, i: number, d: number, desc: string, line: string, state: "ready" | "gen" | "wait", prompt = ""): SceneCard {
  const img = asset(id, "image", `assets/images/${id}.png`, { prompt, provider: "baze", source_tool: "baze_image", cost_usd: 0.04, model: "gemini-image" });
  return {
    id, type: "generated", description: desc, start_seconds: i * d, end_seconds: (i + 1) * d, duration_seconds: d,
    hero_moment: i === 4, framing: "medium", movement: "slow push-in", shot_intent: null, narration: line,
    section_label: `Beat ${i + 1}`, required_assets: [], visual: state === "ready" ? img : null,
    takes: state === "ready" ? [img] : [], generating: state === "gen", generating_tool: state === "gen" ? "baze_image" : null,
    audio: state === "ready" ? [asset(id, "audio", `assets/audio/${id}.mp3`, { provider: "baze", source_tool: "baze_tts", duration_seconds: d })] : [],
  };
}

const COFFEE_SCENES = [
  scene("s1", 0, 5, "Dawn kitchen, one mug on the counter", "Before the world wakes up, there's a moment that's only yours.", "ready", "warm dawn kitchen, single mug, soft window light"),
  scene("s2", 1, 5, "Beans falling in slow motion", "Single-origin beans, roasted this week.", "ready", "macro of coffee beans falling, dark warm backdrop"),
  scene("s3", 2, 5, "Burr grinder close-up", "Ground fresh, every single time.", "ready", "burr grinder close-up, morning haze"),
  scene("s4", 3, 5, "Steam curling from the cup", "Ninety seconds. That's all it asks.", "ready", "steam curling from a cup, backlit"),
  scene("s5", 4, 6, "First sip by the window", "And then, the first sip.", "gen", "person by the window taking a first sip, golden light"),
  scene("s6", 5, 4, "Logo end card", "Ritual. Make the morning yours.", "wait", "logo end card on dark roast brown"),
];

function board(id: string, title: string, pipeline: string, done: number, scenes: SceneCard[], extra: Partial<Board> = {}): Board {
  let t = 0; // scenes play back to back
  for (const sc of scenes) {
    sc.start_seconds = t;
    t += sc.duration_seconds || 0;
    sc.end_seconds = t;
  }
  return {
    project_id: id, title, pipeline: { pipeline_type: pipeline, stages: STAGES.map((n) => ({ name: n, gated: GATED.has(n), produces: [n] })), known: true },
    style_playbook: null, series: null, created_at: new Date((now - 86400) * 1000).toISOString(), has_marker: true,
    has_pipeline_state: true, stages: stages(done), storyboard: scenes.length ? { scenes, total_duration_seconds: scenes.reduce((a, s) => a + (s.duration_seconds || 0), 0), style_playbook: null } : null,
    artifacts: {
      script: { title, sections: scenes.map((s) => ({ id: s.id, label: s.section_label, text: s.narration, start_seconds: s.start_seconds, end_seconds: s.end_seconds })) },
      brief: { title, goal: "Sample brief", audience: "Morning coffee drinkers, 25-40", tone: "warm, calm" },
    },
    media: { renders: [], snapshots: [], music: [{ path: "assets/music/bed.mp3" }] },
    events: [], cost: { total_spent_usd: 1.84, budget_usd: 10, by_provider: { "Claude (agent)": 1.12, baze_image: 0.48, baze_tts: 0.12, baze_script_review: 0.05, music_gen: 0.07 } },
    last_activity: now - 30, live: true, poster: scenes[0]?.visual?.path ?? null, ...extra,
  };
}

const boards: Record<string, Board> = {
  "coffee-ad": { ...board("coffee-ad", "Morning Ritual · coffee ad", "animation", 4, COFFEE_SCENES), style_playbook: "lemo:watercolor" },
  "launch-explainer": board("launch-explainer", "App launch explainer", "animated-explainer", 8, [
    scene("l1", 0, 12, "The problem", "Teams lose hours a week to status meetings.", "ready"),
    scene("l2", 1, 18, "The turn", "What if the update wrote itself?", "ready"),
    scene("l3", 2, 30, "The product", "Meet Standup.", "ready"),
  ], { live: false, last_activity: now - 86400, media: { renders: [{ path: "renders/final.mp4", size: 48_000_000, mtime: now - 86400 }], snapshots: [], music: [] }, cost: { total_spent_usd: 3.07, by_provider: { "Claude (agent)": 2.4, fal_flux: 0.36, elevenlabs_tts: 0.31 } } }),
  "angkor-60s": { ...board("angkor-60s", "Angkor in 60 seconds", "animation", 6, [
    scene("a1", 0, 10, "Sunrise over the moat", "Nine hundred years ago, a city rose from the forest.", "ready"),
    scene("a2", 1, 15, "The builders", "Thousands of hands, one plan.", "ready"),
    scene("a3", 2, 15, "Today", "It still faces the sunrise.", "ready"),
  ], { live: false, last_activity: now - 4 * 86400, media: { renders: [{ path: "renders/draft.mp4", size: 31_000_000, mtime: now - 4 * 86400 }], snapshots: [], music: [] } }), stages: stages(6, true) },
};

let entries: ProjectEntry[] = [
  { id: "coffee-ad", busy: "running", has_session: true, pending: 3, has_files: true },
  { id: "angkor-60s", busy: null, has_session: true, pending: 1, has_files: true },
  { id: "launch-explainer", busy: null, has_session: true, pending: 0, has_files: true },
];

/** Like desktop/timeline.py: the video's own times when there is one, else the plan. */
function timelineOf(b: Board, render: string | null): Timeline {
  const scenes = b.storyboard?.scenes ?? [];
  const planned = b.storyboard?.total_duration_seconds ?? null;
  const path = render || b.media.renders[0]?.path || null;
  // the sample "angkor" video came out longer than its plan, so that state can be seen too
  const length = path ? (planned ?? 0) + (b.project_id === "angkor-60s" ? 12 : 0) : null;
  return {
    title: b.title, render: path ? { path, duration: length, v: 1 } : null, renders: b.media.renders.map((r) => r.path),
    duration: length ?? planned ?? 0, source: scenes.length ? "plan" : null, matches: length != null && length === planned, planned,
    scenes: scenes.map((s) => ({
      id: s.id, start: s.start_seconds ?? 0, end: s.end_seconds ?? 0, title: s.description || s.id, description: s.description,
      narration: s.narration, framing: s.framing ?? null, movement: s.movement ?? null, visual: s.visual?.path ?? null, words: s.narration,
    })),
    captions: scenes.length ? [{ path: path ? "renders/subtitles_en.srt" : null, name: path ? "subtitles_en.srt" : "From the script",
      items: scenes.filter((s) => s.narration).map((s) => ({ start: (s.start_seconds ?? 0) + 0.4, end: (s.end_seconds ?? 0) - 0.4, text: s.narration as string })) }] : [],
    voice: scenes.flatMap((s) => s.audio.map((a) => ({ path: a.path, start: (s.start_seconds ?? 0) + 0.4, end: (s.end_seconds ?? 0) - 0.8, v: 1 }))),
    music: b.media.music[0] ? [{ path: b.media.music[0].path, start: 0, end: length ?? planned ?? 0, v: 1 }] : [],
  };
}
/** Videos saved with other volumes. */
const mixes: Record<string, { from: string; levels: Record<string, number> }> = {};
/** Like desktop/scene_draft.py, shorter. */
const drafts: Record<string, { render: string | null; scenes: DraftScene[] }> = {};
function draftOf(p: string, render: string | null): SceneDraft | null {
  const d = drafts[p];
  if (!d) return null;
  const t = timelineOf(boards[p], render);
  let last = -1;
  const moved: number[] = [];
  const lines: string[] = [];
  let problem: string | null = null;
  for (const s of d.scenes) {
    if (s.from == null) {
      lines.push(`New scene: ${s.note || "you choose the picture."}`);
      if (!s.note && !s.words) problem = "New scene 1 is empty. Say what it shows, or remove it.";
      continue;
    }
    const name = `Scene ${s.from + 1} “${t.scenes[s.from].title}”`;
    if (s.removed) {
      lines.push(`${name}: remove it.`);
      continue;
    }
    if (s.from < last) {
      moved.push(s.from);
      lines.push(`${name}: move it.`);
    }
    last = Math.max(last, s.from);
    if (s.words != null) lines.push(`${name}: change the words to “${s.words}”`);
    if (s.seconds != null) lines.push(`${name}: make it about ${s.seconds} s long.`);
    if (s.note) lines.push(`${name}: ${s.note}`);
  }
  if (!lines.length) return null;
  const message = `Please make these changes to the video:\n\n${lines.map((l) => `- ${l}`).join("\n")}`;
  return { render: d.render, state: "here", scenes: structuredClone(d.scenes), moved, count: lines.length, message, problem, saved: Date.now() / 1000, rev: String(message.length) };
}
function samplePeaks(path: string): Peaks {
  const music = path.includes("music");
  let h = 7;
  for (const c of path) h = (h * 31 + c.charCodeAt(0)) % 9973;
  return { duration: 60, per_second: 20, peaks: Array.from({ length: 1200 }, (_, i) => {
    h = (h * 1103 + 12345) % 9973;
    const swell = music ? 45 + 20 * Math.sin(i / 40) : 70 * Math.abs(Math.sin(i / 9) * Math.sin(i / 31));
    return Math.round(Math.max(2, Math.min(96, swell + (h / 9973) * 18)));
  }) };
}

let n = 0;
const forgotten = new Set<string>();
type NewEvent = ChatEvent extends infer E ? (E extends ChatEvent ? Omit<E, "n" | "t"> & { t?: number } : never) : never;
const ev = (e: NewEvent): ChatEvent => ({ t: now, ...e, n: ++n }) as ChatEvent;
const events: Record<string, ChatEvent[]> = {
  "coffee-ad": [
    ev({ kind: "user", text: "A 30-second ad for our coffee brand Ritual: warm dawn mood, five scenes, calm voice-over, end on the logo.", look: { kind: "lemo", id: "watercolor", name: "Watercolor" } }),
    ev({ kind: "status", status: "queued" }),
    ev({ kind: "session", session_id: "s", model: "claude-sonnet-5-5", mcp: { openmontage: "connected" }, tools: 85, api_key_source: "none" }),
    ev({ kind: "text", text: "Starting the production in the Watercolor look. I'll draft the script first, then plan six scenes." }),
    ev({ kind: "tool", id: "t1", name: "mcp__openmontage__baze_script_review", input: { text: "draft v1", goal: "natural voice-over" } }),
    ev({ kind: "tool_result", id: "t1", is_error: false, text: "Polished: 6 lines, 74 words, 28 s at a calm pace." }),
    ev({ kind: "text", text: "Script approved. Generating the frames now." }),
    ...["s1", "s2", "s3", "s4"].flatMap((s, i) => [
      ev({ kind: "tool", id: `img${i}`, name: "mcp__openmontage__baze_image", input: { prompt: COFFEE_SCENES[i].visual?.prompt, scene: s } }),
      ev({ kind: "tool_result", id: `img${i}`, is_error: false, text: `{"success": true, "path": "assets/images/${s}.png", "cost_usd": 0.04}` }),
    ]),
    ev({ kind: "tool", id: "img4", name: "mcp__openmontage__baze_image", input: { prompt: COFFEE_SCENES[4].visual?.prompt ?? "first sip", scene: "s5" } }),
    ev({ kind: "status", status: "running" }),
  ],
  "angkor-60s": [
    ev({ kind: "user", text: "A 60-second animated history of Angkor Wat, vertical, Khmer and English subtitles." }),
    ev({ kind: "text", text: "The final cut is rendered. Waiting for your review." }),
    ev({ kind: "status", status: "done", cost_usd: 0.62 }),
  ],
  "launch-explainer": [
    ev({ kind: "user", text: "Explain how our app turns meeting notes into tasks, 60 seconds." }),
    ev({ kind: "text", text: "Done. The final render is in Media." }),
    ev({ kind: "status", status: "done", cost_usd: 0.41 }),
  ],
};

const pending: Record<string, PendingCard[]> = {
  "coffee-ad": [
    { id: "c1", kind: "checkpoint", created: now - 120, stage: "scene_plan", summary: "Six scenes, 30 seconds, calm female voice, slow push-ins, warm grade. 1. Dawn kitchen (0-4 s): window light, kettle on. 2. Beans (4-9 s): macro of the roast, \"single origin\" caption. 3. Grind (9-14 s): hand grinder, 1.5x slow motion. 4. Steam (14-19 s): pour-over bloom. 5. First sip (19-25 s): smile, morning street outside. 6. End card (25-30 s): logo on dark roast brown.", decisions: ["Watercolor look (Lemo-Opuscar)", "BAZE for images and voice"], artifacts: ["artifacts/scene_plan.json", "assets/images/s1.png", "assets/images/s2.png", "assets/images/s3.png"], cost_estimate_usd: 0.3 },
    { id: "p1", kind: "permission", created: now - 60, tool_name: "mcp__openmontage__baze_image", input: { prompt: "logo end card on dark roast brown" }, card: { title: "Use a paid tool: baze_image", why: "Scene 6 needs the end card.", what: "baze_image  prompt: logo end card on dark roast brown, 1920x1080", cut: false, risk: null, can_always: true, always_covers: "baze_image", paid: true, cost_estimate_usd: 0.04, cost_note: null } },
    { id: "q1", kind: "question", created: now - 30, question: "Which voice for the narration?", context: "All three are BAZE Gemini voices.", options: [{ label: "Warm female", description: "calm, slightly husky (recommended)" }, { label: "Bright male", description: "energetic, morning-show" }, { label: "No voice", description: "music and captions only" }] },
  ],
  "angkor-60s": [
    { id: "c2", kind: "checkpoint", created: now - 4 * 86400, stage: "compose", summary: "Final cut: 60 s, vertical, subtitles burned in.", artifacts: ["renders/draft.mp4"], decisions: [], cost_estimate_usd: null },
  ],
};

const LEMO = [
  ["chalkboard", "Chalkboard", "Sketch & Board", "Chalk writes a popular claim, wipes it, and traces a character back three thousand years.", ["Word origins", "Myth-busting", "Lessons"], 49],
  ["neon-tubes", "Neon tubes", "Light & Glow", "Bent glass tubes buzz on one by one to spell out a night-city story.", ["Launches", "Music", "Hooks"], 41],
  ["watercolor", "Watercolor", "Paint & Paper", "Washes bloom and dry into a gentle travel memory.", ["Stories", "Travel", "Culture"], 63],
  ["lidar-survey", "LiDAR survey", "Data & Scan", "A point cloud sweeps a ruined temple and rebuilds it.", ["Places", "Architecture", "Science"], 55],
  ["blueprint", "Blueprint", "Technical", "White lines draft a machine on blue paper, then it moves.", ["How it works", "Products"], 46],
  ["art-deco", "Art Deco", "Print & Poster", "Gold fans and stepped type stage a 1920s launch.", ["Brands", "Events"], 38],
] as const;

let library: Library = {
  lemo_installed: true,
  lemo: LEMO.map(([slug, name, category, line, uses, dur]) => ({
    id: `lemo:${slug}`, source: "lemo", slug, name, category, line, uses: [...uses], needs: [], film_title: `${name} demo`,
    duration_s: dur, frame_s: dur / 2, poster: true, subtitles: true, film_cached: slug === "chalkboard", download: null,
    credit: "Lemo-Opuscar by Lemomo (LemoLab) · demo films CC BY 4.0",
  })),
  openmontage: [
    { id: "om:anime-ghibli", source: "openmontage", slug: "anime-ghibli", name: "Anime Ghibli", mood: "warm, whimsical, contemplative, magical", pace: "slow", best_for: "Narrative animations, nature-themed stories, emotional storytelling", palette: ["#2D5016", "#1B4332", "#FFB347", "#FF6B9D", "#A8E6CF", "#0A0A1A"] },
    { id: "om:clean-professional", source: "openmontage", slug: "clean-professional", name: "Clean Professional", mood: "polished, trustworthy, clear", pace: "moderate", best_for: "Corporate explainers, educational content, SaaS demos", palette: ["#2563EB", "#1E40AF", "#F59E0B", "#10B981", "#FFFFFF"] },
    { id: "om:flat-motion-graphics", source: "openmontage", slug: "flat-motion-graphics", name: "Flat Motion Graphics", mood: "energetic, modern, bold", pace: "fast", best_for: "Social media explainers, TikTok/Reels, product launches", palette: ["#7C3AED", "#4F46E5", "#EC4899", "#06B6D4", "#0F172A"] },
    { id: "om:minimalist-diagram", source: "openmontage", slug: "minimalist-diagram", name: "Minimalist Diagram", mood: "focused, technical, precise", pace: "deliberate", best_for: "Technical deep-dives, architecture explainers", palette: ["#1A1A2E", "#16213E", "#E94560", "#0F3460", "#FAFAFA"] },
    { id: "om:premium-minimalist", source: "openmontage", slug: "premium-minimalist", name: "Premium Minimalist", mood: "calm, editorial, precise", pace: "deliberate", best_for: "Investor updates, product narratives, high-trust launches", palette: ["#111827", "#374151", "#2563EB", "#0F766E", "#F9FAFB"] },
    { id: "om:sky-spectrum", source: "openmontage", slug: "sky-spectrum", name: "Sky Spectrum", mood: "curious, bright, clear-headed", pace: "moderate", best_for: "Science explainers about light, colour and the atmosphere", palette: ["#0B1D3A", "#F28A5B", "#FFE3A8"] },
  ],
  youtube: [
    ["pfTXyPhPLrE", "Make an Ad for Your Game | OpenMontage Studio"],
    ["BVOlBgCi6Fo", "Introducing Commonrooms | Free and OpenSource"],
    ["0Hg9nVUDe4Q", "The Forest Remembers | A short story by OpenMontage"],
    ["tmWfWPaCw1w", "A 3D Skiing Game Ad Built with Code | Salt Run"],
    ["03I9Kk3EmpQ", "There's a Whole Town Under This Boat | OpenMontage Studio"],
    ["RX-ZNb_hjc4", "The Smallest Pawn Takes on a Giant | OpenMontage Studio"],
  ].map(([video_id, title], i) => ({
    id: `yt:${video_id}`, source: "youtube" as const, video_id, title, description: "", channel: "@OpenMontage",
    published: new Date((now - i * 6 * 86400) * 1000).toISOString(), thumb: `https://i.ytimg.com/vi/${video_id}/hqdefault.jpg`,
    url: `https://www.youtube.com/watch?v=${video_id}`, style: i === 2 ? "om:anime-ghibli" : null,
  })),
  references: [],
  channels: { "@OpenMontage": { id: "UCqyjmPuKk_gWN4yI85-i8Ew", synced: now - 3600 } },
  sync: { running: false, last: { added: 0, errors: [], synced: now - 3600 } },
};

let app: AppSettings = { model: "", timeout_min: 360, stall_min: 15, stall_tool_min: 90, person_wait_min: 10, checkpoint_wait_min: 30, approvals: "ask" };
const settings: Settings = {
  sections: [
    { title: "BAZE API Gateway", help: "Images, script review and Gemini voices through one key. https://docs.mindlogic.ai", fields: [{ key: "BAZE_API_KEY", default: "", help: "Your BAZE key.", kind: "secret", optional: false, links: [] }] },
    { title: "Image + video gateway", help: "FLUX images, Google Veo, Kling and MiniMax video. Get a key: https://fal.ai/dashboard/keys", fields: [{ key: "FAL_KEY", default: "", help: "", kind: "secret", optional: false, links: [] }, { key: "FAL_AI_API_KEY", default: "", help: "Alias for FAL_KEY (some SDKs/docs use this name); either one is read.", kind: "secret", optional: true, links: [] }] },
    { title: "ElevenLabs", help: "Voices, music and sound effects.", fields: [{ key: "ELEVENLABS_API_KEY", default: "", help: "", kind: "secret", optional: false, links: [] }] },
    { title: "Google (one key unlocks image gen + TTS + video)", help: "Google Imagen images, Google Cloud TTS (700+ voices).", fields: [{ key: "GOOGLE_API_KEY", default: "", help: "", kind: "secret", optional: false, links: [] }, { key: "GOOGLE_APPLICATION_CREDENTIALS", default: "", help: "Path to a service-account JSON file.", kind: "path", optional: false, links: [] }] },
    { title: "MiniMax official direct API", help: "First-party image generation plus MiniMax video.", fields: [{ key: "MINIMAX_API_KEY", default: "", help: "", kind: "secret", optional: false, links: [] }, { key: "MINIMAX_REGION", default: "global", help: "Optional: global (default) or cn.", kind: "text", optional: true, links: [] }] },
    { title: "Local", help: "Run models on this PC.", fields: [{ key: "VIDEO_GEN_LOCAL_ENABLED", default: "false", help: 'Set to "true" to enable local video.', kind: "bool", optional: true, links: [] }] },
  ],
  status: { BAZE_API_KEY: { set: true, hint: "…9f2a" }, ELEVENLABS_API_KEY: { set: true, hint: "…71c0" }, MINIMAX_REGION: { set: true, value: "global" } },
  app, app_fields: [
    { name: "model", default: "", kind: "text", min: null, max: null, label: "Claude model", help: "Alias or id for every turn (sonnet, opus, haiku…). Empty: Claude Code's default.", choices: [{ value: "", label: "Claude Code's default" }, { value: "sonnet", label: "Sonnet (balanced)" }, { value: "opus", label: "Opus (most capable)" }, { value: "haiku", label: "Haiku (fastest)" }] },
    { name: "timeout_min", default: 360, kind: "number", min: 5, max: 1440, label: "Longest turn (minutes)", help: "A turn running longer is stopped." },
    { name: "stall_min", default: 15, kind: "number", min: 1, max: 600, label: "Stall limit (minutes)", help: "Stopped when nothing happens for this long." },
    { name: "stall_tool_min", default: 90, kind: "number", min: 1, max: 1440, label: "Stall limit while a tool runs (minutes)", help: "A render can be quiet for a long time." },
    { name: "person_wait_min", default: 10, kind: "number", min: 1, max: 240, label: "Question / permission wait (minutes)", help: "After this, the agent ends its turn with the question." },
    { name: "checkpoint_wait_min", default: 30, kind: "number", min: 1, max: 1440, label: "Checkpoint wait (minutes)", help: "How long a stage review waits for you." },
    { name: "approvals", default: "ask", kind: "choice", min: null, max: null, label: "Approving commands",
      help: "Auto: the agent runs commands without asking, except deleting files, changing git or Windows, and paid steps. Full auto never asks.",
      choices: [{ value: "ask", label: "Ask me (default)" }, { value: "auto", label: "Auto: ask only for deleting, git, Windows changes and paid steps" }, { value: "full", label: "Full auto: never ask" }] },
  ],
  env_file_exists: true, stored_count: 3, voice_clip: null,
};
const tools: Tools = {
  built: now - 600, building: false, available: 48, total: 168, errors: [],
  unlocks: {
    BAZE_API_KEY: [{ name: "baze_image", available: true }, { name: "baze_script_review", available: true }, { name: "baze_tts", available: true }],
    FAL_KEY: [{ name: "fal_flux", available: false }, { name: "veo_video", available: false }, { name: "kling_video", available: false }],
    ELEVENLABS_API_KEY: [{ name: "elevenlabs_tts", available: true }, { name: "elevenlabs_music", available: true }],
    GOOGLE_API_KEY: [{ name: "google_imagen", available: false }, { name: "google_tts", available: false }],
  },
};
// ?mock&firstrun: Lemo-Opuscar missing, so Setup gates the app (the first-run experience).
const FIRST_RUN = typeof location !== "undefined" && new URLSearchParams(location.search).has("firstrun");
// background jobs (installs, updates): each step takes ~1.2 s in the sample
const jobs: Record<string, { title: string; steps: string[]; t0: number; done?: () => void }> = {};
function jobState(name: string): Job {
  const j = jobs[name];
  const step = Math.min(j.steps.length, Math.floor((Date.now() - j.t0) / 1200));
  const finished = step >= j.steps.length;
  if (finished && j.done) { j.done(); j.done = undefined; }
  return { name, title: j.title, status: finished ? "done" : "running", steps: j.steps, step, error: null,
    lines: j.steps.slice(0, step + 1).flatMap((s) => [`== ${s}`, "(sample output)"]), started: j.t0 / 1000, finished: finished ? Date.now() / 1000 : null };
}
function mockJob(name: string, title: string, steps: string[], done?: () => void): Job {
  if (!jobs[name] || jobState(name).status !== "running") jobs[name] = { title, steps, t0: Date.now(), done };
  return jobState(name);
}

const setup: Setup = {
  ready: !FIRST_RUN,
  checks: [
    { id: "claude", group: "claude", label: "Claude Code installed", ok: true, detail: "claude.exe", fix: "", needed: true, action: "install_claude" },
    { id: "claude_login", group: "claude", label: "Signed in to Claude Code", ok: true, detail: "signed in (claude.ai)", fix: "", needed: true, action: "claude_login" },
    { id: "python", group: "engine", label: "Python environment and packages", ok: true, detail: ".venv", fix: "", needed: true, action: "python_env" },
    { id: "node", group: "engine", label: "Node.js 20 or newer", ok: true, detail: "v22.11.0", fix: "", needed: true, action: "install_node" },
    { id: "ffmpeg", group: "engine", label: "ffmpeg", ok: true, detail: "ffmpeg version 7.1", fix: "", needed: true, action: "install_ffmpeg" },
    { id: "npm", group: "engine", label: "Remotion / HyperFrames packages", ok: false, detail: "remotion-composer/node_modules missing", fix: "Run npm install in remotion-composer.", needed: false, action: "npm_install" },
    { id: "git", group: "engine", label: "Git", ok: true, detail: "git.exe", fix: "", needed: true, action: "install_git" },
    { id: "provider_tts", group: "providers", label: "A voice provider", ok: true, detail: "baze_tts, elevenlabs_tts", fix: "", needed: false, action: "" },
    { id: "provider_image_generation", group: "providers", label: "An image provider", ok: true, detail: "baze_image", fix: "", needed: false, action: "" },
    { id: "opuscar", group: "styles", label: "Lemo-Opuscar style library", ok: !FIRST_RUN, detail: FIRST_RUN ? "not installed" : "~/lemo-opuscar", fix: "Clone the library and install its packages.", needed: true, action: "opuscar_install" },
  ],
};

const wait = (ms = 120) => new Promise((r) => setTimeout(r, ms));
const summary = (b: Board): BoardSummary => {
  const active = b.stages.find((s) => s.status === "in_progress" || s.status === "awaiting_human");
  return {
    project_id: b.project_id, title: b.title, series: b.series, pipeline_type: b.pipeline.pipeline_type, has_pipeline_state: true,
    poster: b.poster, live: b.live, last_activity: b.last_activity, active_stage: active?.name ?? null,
    awaiting_human: active?.status === "awaiting_human", stage_states: b.stages.map((s) => ({ name: s.name, status: s.status })),
    completed_count: b.stages.filter((s) => s.status === "completed").length, render_count: b.media.renders.length,
    scene_count: b.storyboard?.scenes.length ?? 0,
  };
};
const fail = (status: number, detail: string) => Object.assign(new Error(detail), { status });

function entry(p: string): ProjectEntry {
  let e = entries.find((x) => x.id === p);
  if (!e) {
    e = { id: p, busy: null, has_session: false, pending: 0, has_files: false };
    entries = [e, ...entries];
  }
  return e;
}

export async function mockFetch(method: string, path: string, body?: any, raw?: Blob | File): Promise<unknown> {
  await wait();
  const url = new URL(path, "http://mock");
  const parts = url.pathname.split("/").filter(Boolean).map(decodeURIComponent); // ["api", ...]
  const [, a, b, c, d] = parts;
  if (method === "GET") {
    if (a === "status") return { auth: { loggedIn: true, authMethod: "claude.ai" }, app };
    if (a === "projects" && !b) return entries.map((e) => ({ ...e, pending: (pending[e.id] || []).length }));
    if (a === "board") return Object.values(boards).map(summary);
    if (a === "projects" && b) {
      const p = b;
      if (c === "state") return { id: p, busy: entry(p).busy, meta: {} };
      if (c === "events") return (events[p] || []).filter((e) => e.n > Number(url.searchParams.get("after") || 0));
      if (c === "pending") return structuredClone(pending[p] || []);
      if (c === "approvals") return { rules: forgotten.has(p) ? [] : p === "coffee-ad" ? [{ kind: "tool", value: "baze_tts" }] : [] };
      if (c === "timeline" || c === "peaks") {
        if (!boards[p]) throw fail(404, `unknown project: ${p}`);
        return c === "peaks" ? samplePeaks(url.searchParams.get("path") || "") : timelineOf(boards[p], url.searchParams.get("render"));
      }
      if (c === "scene-draft") return { draft: draftOf(p, url.searchParams.get("render")) };
      if (c === "board") {
        if (!boards[p]) throw fail(404, `unknown project: ${p}`);
        return structuredClone(boards[p]);
      }
    }
    if (a === "library") return structuredClone(library);
    if (a === "settings") return { ...settings, app };
    // copies, so React sees a new object after a write (like JSON from the real server)
    if (a === "setup") return structuredClone(setup);
    if (a === "tools") return structuredClone(tools);
    if (a === "jobs" && jobs[b]) return jobState(b);
    if (a === "jobs") throw fail(404, "no such job");
  }
  if (a === "projects" && c === "scene-draft" && method !== "GET") {
    if (method === "PUT") {
      drafts[b] = { render: body.render, scenes: body.scenes };
      return { draft: draftOf(b, body.render) };
    }
    const sent = method === "POST" ? draftOf(b, drafts[b]?.render ?? null) : null;
    if (method === "POST") await mockFetch("POST", `/api/projects/${b}/send`, { text: sent?.message });
    delete drafts[b];
    return { ok: true };
  }
  if (a === "projects" && c === "sound" && method === "POST") {
    const board = boards[b];
    const { from, levels } = mixes[body.render] ?? { from: body.render, levels: {} };
    if (d === "save") {
      const path = from.replace(/(\.\w+)$/, `_sound${Object.keys(mixes).length + 1}$1`);
      mixes[path] = { from, levels: body.levels };
      const original = board.media.renders.find((r) => r.path === from) ?? board.media.renders[0];
      board.media.renders = [{ ...original, path }, ...board.media.renders];
      return { path };
    }
    const one = b === "angkor-60s"; // a sample of a video whose sounds can't be told apart
    return { key: "sample", from, levels, layers: one ? [] : ["voice", "music", "other"], audible: one ? [] : ["voice", "music", "other"],
      table: one ? [] : [[0.8, 0, 0], [0, 0.15, 0], [0, 0, 0.05]], scale: 0.5, min: -12, max: 6 };
  }
  if (method === "POST") {
    if (a === "window" && b === "attention") return { ok: false };
    if (a === "projects" && c === "send") {
      const p = b, e = entry(p);
      if (e.busy) throw fail(409, "A turn is already queued or running for this project");
      const names = (body.attachments || []).map((a: string) => a.replace(/^inputs\//, ""));
      (events[p] ||= []).push(ev({ kind: "user", text: body.text || "(See the attached files.)", look: body.look, ...(names.length ? { attachments: names } : {}) }), ev({ kind: "status", status: "queued" }));
      e.busy = "running";
      e.has_session = true;
      setTimeout(() => {
        events[p].push(ev({ kind: "text", text: "(Sample reply) The agent's answer streams in here, with its tool calls as rows." }), ev({ kind: "status", status: "done", cost_usd: 0.02 }));
        e.busy = null;
      }, 1500);
      return { ok: true, turn: "mock" };
    }
    if (a === "projects" && c === "attachments") {
      const name = url.searchParams.get("name") || "file";
      if (!/\.(pdf|pptx|docx|txt|md|csv|json|png|jpe?g|webp|gif)$/i.test(name)) throw fail(400, `${name}: attach slides (.pptx), PDFs, Word (.docx), text or pictures`);
      return { path: `inputs/${name}`, name, size: raw?.size ?? 0, text: /\.(pptx|docx)$/i.test(name) };
    }
    if (a === "projects" && c === "stop") {
      entry(b).busy = null;
      (events[b] ||= []).push(ev({ kind: "status", status: "cancelled" }));
      return { stopped: true };
    }
    if (a === "projects" && c === "answer") {
      const list = pending[b] || [];
      if (!list.some((x) => x.id === d)) throw fail(404, "no such open request");
      pending[b] = list.filter((x) => x.id !== d);
      return { ok: true };
    }
    if (a === "library" && b === "sync") return library.sync;
    if (a === "library" && b === "lemo" && d === "film") {
      const s = library.lemo.find((x) => x.slug === c);
      if (!s) throw fail(400, "not a style in the installed Lemo-Opuscar library");
      s.download = { done: 0, total: 40_000_000, error: null, finished: false };
      setTimeout(() => Object.assign(s, { film_cached: true, download: { done: 40_000_000, total: 40_000_000, error: null, finished: true } }), 2000);
      return s.download;
    }
    if (a === "library" && b === "youtube") {
      const v = library.youtube.find((x) => x.video_id === c);
      if (v) v.style = body.style;
      return { ok: true };
    }
    if (a === "library" && b === "references") {
      if (c === "youtube") {
        const m = String(body.url || "").match(/(?:v=|youtu\.be\/|shorts\/)([A-Za-z0-9_-]{11})/);
        if (!m) throw fail(400, "That doesn't look like a YouTube video link.");
        const ref: Reference = { id: `ref-${Math.random().toString(16).slice(2, 14).padEnd(12, "0")}`, source: "reference", kind: "youtube", video_id: m[1], url: `https://www.youtube.com/watch?v=${m[1]}`, name: body.name || `YouTube ${m[1]}`, added: Date.now() / 1000, saved: false };
        library = { ...library, references: [ref, ...library.references] };
        return ref;
      }
      if (c === "upload") {
        const name = url.searchParams.get("name") || "video.mp4";
        if (!/\.(mp4|mov|webm|mkv|m4v)$/i.test(name)) throw fail(400, "upload a video file (.m4v, .mkv, .mov, .mp4, .webm)");
        const ref: Reference = { id: `ref-${Math.random().toString(16).slice(2, 14).padEnd(12, "0")}`, source: "reference", kind: "upload", name, size: raw?.size ?? 0, file: name, added: Date.now() / 1000, saved: false };
        library = { ...library, references: [ref, ...library.references] };
        return ref;
      }
      const ref = library.references.find((x) => x.id === c);
      if (!ref) throw fail(400, "no such reference");
      library = { ...library, references: body.remove ? library.references.filter((x) => x !== ref) : library.references.map((x) => (x === ref ? { ...x, saved: !!body.saved } : x)) };
      return { ok: true };
    }
    if (a === "setup" && b === "run") {
      const check = setup.checks.find((x) => x.action === body.action);
      if (!check) throw fail(400, `unknown action '${body.action}'`);
      const name = `setup:${body.action}`;
      const status = mockJob(name, check.label, ["Downloading", "Installing its packages"], () => {
        check.ok = true;
        check.detail = "installed just now";
        setup.ready = setup.checks.every((x) => x.ok || !x.needed);
      });
      return { started: true, title: check.label, job: name, status, note: "Working on it here: no window needed." };
    }
    if (a === "settings" && b === "keys") {
      for (const [k, v] of Object.entries(body.changes as Record<string, string | null>))
        settings.status[k] = v ? (k.endsWith("KEY") ? { set: true, hint: "…" + v.slice(-4) } : { set: true, value: v }) : { set: false };
      return { ok: true, status: settings.status };
    }
    if (a === "settings" && b === "app") {
      app = { ...app, ...body };
      return { ok: true, app };
    }
    if (a === "settings" && b === "check") {
      const st = settings.status[body.key];
      return st?.set ? { ok: true, detail: body.key === "BAZE_API_KEY" ? "BAZE answered: 214 models available" : "Ready: the key itself is checked on the first real call", tools: [] }
        : { ok: false, detail: `${body.key} is not set`, tools: [] };
    }
    if (a === "settings" && b === "voice-clip") {
      settings.voice_clip = { seconds: 9.65 };
      return { ok: true, voice_clip: settings.voice_clip };
    }
    if (a === "settings" && b === "import") {
      if (typeof body?.text !== "string") return { ok: true, imported: [], unknown: [], missing_files: [] };
      const names = [...body.text.matchAll(/^\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(\S.*)$/gm)].map((m) => m[1]);
      const known = names.filter((k) => k in settings.status);
      for (const k of known) settings.status[k] = k.endsWith("KEY") ? { set: true, hint: "…demo" } : { set: true, value: "(imported)" };
      return { ok: true, imported: known, unknown: names.filter((k) => !(k in settings.status)), missing_files: [] };
    }
    if (a === "settings" && b === "export") return { ok: true, exported: Object.keys(settings.status), path: "C:/OpenMontage/.env" };
    if (a === "tools" && b === "refresh") return { ok: true };
  }
  if (method === "DELETE" && a === "projects" && c === "attachments") return { ok: true };
  if (method === "DELETE" && a === "projects" && c === "approvals") {
    forgotten.add(b);
    return { ok: true };
  }
  if (a === "update") {
    const version = { ok: true, commit: "3070398", date: new Date((now - 2 * 86400) * 1000).toISOString(), subject: "feat(desktop): delete a project", branch: "main", local_changes: [] };
    const remote = { upstream: "origin/main", behind: 2, ahead: 0, changes: ["feat(desktop): app icon and Setup.exe", "fix(desktop-web): smoother chat scrolling"] };
    if (method === "POST" && b === "run") return { ok: true, note: "(Sample) The app would close, update in a window, and open again." };
    if (method === "POST" && b === "start")
      return mockJob("update", "Update AI Director", ["Getting ready", "Downloading the new version", "Looking at what changed", "Python packages", "App page: packages", "App page: building", "Remotion packages", "Remotion browser"]);
    if (method === "POST" && b === "restart") return { ok: true };
    return { version, checked: b === "check" ? Date.now() / 1000 : null, remote: b === "check" ? remote : null, error: null, can_update: true };
  }
  if (method === "DELETE" && a === "projects" && b && !c) {
    if (entry(b).busy) throw fail(409, "The agent is working on this project: stop it first, then delete.");
    entries = entries.filter((x) => x.id !== b);
    delete boards[b];
    delete events[b];
    delete pending[b];
    return { ok: true, deleted: b };
  }
  throw fail(404, `mock: no route for ${method} ${url.pathname}`);
}

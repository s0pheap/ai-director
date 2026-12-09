# Desktop page: how the screens are split

The page in `desktop/web` (React + Vite + TypeScript) replaces the old single-file page and Backlot's
pages. The foundation (shell, shared UI, API client, live updates, store, sample data) is shared;
each screen group is owned by one builder. Build output: `desktop/ui/dist` (gitignored; `install.ps1`
builds it, the server falls back to `desktop/ui/index.html` when it is missing).

## Who owns what

| Owner   | Folder (only edit here)                                   | Screens |
|---------|-----------------------------------------------------------|---------|
| studio  | `src/screens/project/studio/`, `src/screens/project/needs/` | Studio tab (chat, tool rows, composer, stop), Needs-you column (question / permission / checkpoint cards) |
| board   | `src/screens/project/board/`                              | Storyboard, Script, Media tabs |
| timeline | `src/screens/project/timeline/`                         | Timeline tab: player, scenes, captions, voice and music in time; scene changes as a draft for the agent; the volume of voice and music |
| look    | `src/screens/home/`, `src/screens/look/`                  | Home (prompt + recent projects), Pick a look (`mode="pick"`), Style library (`mode="browse"`) |
| setup   | `src/screens/setup/`, `src/screens/settings/`             | Setup checklist, Settings (keys, app limits, tools, theme) |

Foundation (do not edit; ask in your report if it needs a change): `src/api/*`, `src/app/*`, `src/ui/*`,
`src/styles/*`, `src/App.tsx`, `src/main.tsx`, `src/screens/project/ProjectScreen.tsx`, `tests/`.
Keep each placeholder's exported component name and props exactly.

## Rules

- **Data:** only through `api` and `urls` from `src/api/client.ts`. Types are in `src/api/types.ts`.
  Never call `fetch` yourself. Refresh with `useLive(project, kinds)` from `src/api/live.ts` (it ticks
  on server notices and polls when the stream is down); no timers of your own except short UI ones.
- **Navigation and app state:** `useApp()` from `src/app/store.tsx` (`go`, `route`, `projects`,
  `refreshProjects`, `status`, `setup`, `ready`, `refreshSetup`, `draft`, `setDraft`, `slugFor`).
- **Look:** use the components in `src/ui` (Button, IconButton, Icon, Pill, Badge, Dot, Frame, Tabs,
  Segmented, Field, Modal, Progress, Spinner, Empty, useToast, and the formatters). Put your CSS in one
  file next to your screen (e.g. `studio.css`, imported by your component). Every class you add starts
  with your prefix: `studio-`, `needs-`, `board-`, `tl-` (timeline), `home-`, `look-`, `setup-`, `settings-`.
  Use only the variables in `src/styles/tokens.css` (no raw colours, fonts or font sizes), and
  `var(--pad)` for screen side padding.
- **Design:** match `design/mockup.html` (open it in a browser; it is clickable). Dark, calm,
  Instrument Serif titles, one accent (ember) for "needs you" and active things.
- **Sizes:** works at 1440, 760 and 400 px wide with no sideways scroll. Respect `prefers-reduced-motion`.
- **Sample data:** open the page with `?mock` (and `?mock&firstrun` for the first-run Setup). Every
  route answers from `src/api/mock.ts`, writes change that state. Do not start the real app's turns:
  a real turn costs money.
- **Text:** plain, short, friendly English. No developer words in the UI (no "session", "MCP", "SSE").
- **Never** show or log a key's value (Settings shows `hint` only), never put a path from this PC
  into code, and never add a dependency without saying why in your report.

## Data each screen gets

- **ProjectScreen** loads the board (`api.board`) and passes `TabProps { project, board, reloadBoard }`
  to every tab and to `NeedsPanel`. `board` is null for a brand-new production (no files yet).
- **Studio:** `api.events(p, after)` (incremental, `n` is the cursor), `api.state(p)`,
  `api.send(p, text)`, `api.stop(p)`. Event kinds: see `ChatEvent` in types.ts. `user.look` is the look
  picked for the first message. Tool rows: name without the `mcp__openmontage__` prefix, short input
  summary, result folded open on click, error in `--bad`.
- **Needs you:** `api.pending(p)` and `api.answer(p, id, CardAnswer)`; refresh on `useLive(p, ["cards"])`.
  Question: options as buttons + free text. Permission: show `card` (title, why, what),
  Allow once / Always (when `can_always`) / Deny with an optional note. Checkpoint: stage, summary,
  decisions, artifact thumbnails (`urls.thumb`), Approve / Ask for changes (note).
- **Board tabs:** everything from `board` (`storyboard.scenes` with `visual`, `takes`, `generating`,
  `audio`; `artifacts.script`; `media.renders`). Media from `urls.media` / `urls.thumb`.
- **Timeline:** `api.timeline(p, render?)` and `api.peaks(p, path)` (desktop/timeline.py). `matches: false` with a
  render means the scene times are only the plan's: say so, never stretch them to fit. Scene changes never touch
  the production's files: `api.saveSceneDraft` keeps them (desktop/scene_draft.py), the server writes the message,
  and `api.sendSceneDraft(p, rev)` sends exactly the version the person read. Volumes need no agent: `api.openSound`
  takes the video's sound apart (desktop/sound.py), `urls.soundLayers` plays the layers in place of the video's own
  sound, and `api.saveSound` writes a new video next to the old one. `gains()` is the same on both sides, so what is
  saved is what was heard.
- **Home:** prompt box + chips (`Draft.pipeline`, `Draft.format`); Send stores the draft with
  `setDraft({ text, pipeline, format, project: slugFor(text, projects.map(p => p.id)) })` and goes to
  `{ view: "look" }`. Below: recent projects from `useApp().projects` (poster via `urls.thumb`).
- **Pick a look / Library:** `api.library()`; tabs Lemo-Opuscar, OpenMontage, From YouTube, My references.
  Pick mode: choose one (or "Let the agent propose"), then `api.send(draft.project, draft.text + hints,
  { kind, id, name })` with kind `lemo | openmontage | youtube | reference | agent`, then `setDraft(null)`,
  `refreshProjects()` and `go({ view: "project", project, tab: "studio" })`. Without a draft, pick mode
  sends you Home. Lemo cards: poster (`urls.lemoPoster`), film plays after `api.downloadFilm` (progress
  from `download`), credit line shown. YouTube: thumbnail, play inline via `urls.youtubeEmbed`, tag a
  style (`api.tagVideo`), Sync button. References: paste a link (`api.addYoutubeReference`), upload
  (`api.uploadReference`, drag and drop too), save / remove.
- **Setup:** `useApp().setup` + `refreshSetup(true)`; checks grouped by `group`; a failing check shows
  `fix` and a button for `action` (`api.runFix`). When `ready` turns true, offer "Start making videos".
- **Settings:** `api.settings()` sections of fields: secret fields show `hint` and a replace/clear box,
  never the value; `api.saveKeys`, `api.checkKey`, `api.importEnv`, `api.exportEnv`; app limits from
  `app_fields` (`api.saveApp`); tools (`api.tools`, `api.refreshTools`, `unlocks` per key); theme via
  `getTheme`/`setTheme` from `src/ui`.

## Done means

`npm run build` passes (typecheck + build), `MSYS_NO_PATHCONV=1 python tests/shots.py <your routes>`
prints no errors, and you looked at the screenshots at all three widths.

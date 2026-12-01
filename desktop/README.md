# AI Director (the OpenMontage desktop app)

AI Director makes videos with OpenMontage by driving **your own** Claude Code: you describe the video,
pick a look, and approve each step. It runs on your PC; nothing is hosted for anyone else.

## Install on a teammate's PC (Windows)

**Easiest:** download **[AI-Director-Setup.exe](https://github.com/s0pheap/ai-director/releases/latest/download/AI-Director-Setup.exe)**
(GitHub builds it on every push to `main`: `.github/workflows/desktop.yml`) and double-click it. If Windows says
"Windows protected your PC" (the Setup isn't signed): **More info > Run anyway**. It needs no administrator
rights. It is about 450 MB, with everything inside, so installing needs no internet and opens no other
window (a minute or two):

- the programs: Python 3.12 (with the app's packages), Node.js, ffmpeg and Git, in
  `%LOCALAPPDATA%\Programs\AI Director\runtime` (the app puts them first on its PATH)
- the app, ready to run, in `%LOCALAPPDATA%\Programs\AI Director\app`: the code with its git history
  (so the in-app Update works), the built page, the Remotion packages and the browser Remotion renders with
- **AI Director** on the desktop and in the Start menu

On its first start the app installs the **Lemo-Opuscar** style library by itself (about 560 MB, kept
out of the Setup because the download is public); the Setup page shows the progress.

Running the Setup again on a PC that already has AI Director keeps that copy's code (it updates itself).
If preparing the bundled app fails, the Setup falls back to the old way: `install.ps1` in a window, which
downloads the code and installs anything missing, ends with a summary of what is OK, added or missing,
and writes `%LOCALAPPDATA%\OpenMontageDesktop\install.log`. No shortcut is left behind for an app that
did not install.

**Without the Setup:** from a copy of this repo, run
`powershell -ExecutionPolicy Bypass -File install.ps1` (same steps; the code stays where it is).

**First start:** the Setup page shows what is still missing: Claude Code and signing in to it (the
sign-in opens a window to type in), and Lemo-Opuscar while it installs. Fixes that need no answers
(Lemo-Opuscar, Remotion packages, Python packages, installing Claude Code) run inside the app with a
progress bar, not in a terminal. Then add provider keys in **Settings > Provider keys**: BAZE, ElevenLabs, and
on the lab network the **Lab voice** card: the narration server's address and key (`VOXCPM_TTS_URL`,
`VOXCPM_TTS_API_KEY`) and the aligner's own address and key (`VOXCPM_ALIGN_URL`, `VOXCPM_ALIGN_API_KEY`);
`VOXCPM_ALIGN_TAU` (a pass mark for word scores) is optional, and so are `VOXCPM_VOICE` (empty: the
team voice, sopheap) and `VOXCPM_REFERENCE_AUDIO_PATH` (empty: the team voice clip the Setup installs;
`none`: no cloning).

**Approving commands:** the switch beside the chat box (also **Settings > App > Approving commands**).
**Ask me** (default) shows a card for anything beyond the everyday commands. **Auto** runs commands by
itself and still asks before deleting files, changing git or Windows, commands it can't read step by
step, and paid steps. **Full auto** never asks. In every mode the `.env` file, the app's own files,
`.git` and `.claude` stay blocked, and stage reviews (checkpoints) still wait for you. A switch applies
at once, even during a run.

**From the team:** you get a `.env` file (keys and addresses) and the voice clip (`.wav`) privately, not
through GitHub. **Settings > Import / export > Choose files…** and pick both.
Keys stay on that PC, in the app's private store; the agent never sees them.

## Update

**Settings > Updates** (the sidebar also says "Update available") > **Update now**. It updates inside the
app, with no window: it pulls the code, then redoes only what the change needs (Python packages, the app
page, the Remotion packages). Then **Restart AI Director** opens the new version. Projects, keys and
settings stay. It won't update while a video is being made, or when that copy has its own code changes.
If a step fails, **Full update in a window** runs `install.ps1` as before.

## Uninstall

Windows Settings > Apps > **AI Director** > Uninstall. It asks whether to also delete your projects,
the downloaded code, your saved keys and settings (default: keep them).

## Build the Setup

```powershell
winget install --id JRSoftware.InnoSetup -e --scope user     # once
powershell -ExecutionPolicy Bypass -File installer\build.ps1            # everything inside (code from main)
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -NoApp      # programs only: the code downloads on install
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -NoRuntime  # small Setup, nothing inside
```

`installer\fetch-runtime.ps1` (run by `build.ps1`) downloads the programs into `installer\runtime`
(kept out of git) and installs the app's Python packages into that Python; `-RefreshRuntime` downloads
them again. `installer\prepare-app.ps1` (also run by `build.ps1`) clones the code into `installer\app`,
builds the page and installs the Remotion packages and browser with those programs. Installed copies
pick up new packages through the Update button; GitHub rebuilds the Setup whenever `requirements*.txt`,
`remotion-composer/package*.json`, `desktop/`, `installer/` or `install.ps1` change on `main`, installs
it on the build machine and starts the app from it before publishing.

Building it yourself puts the team voice clip in (from `installer\voice\reference.wav`); the GitHub
release never has it, because release downloads of a public repo are public.

Output: `installer\Output\AI Director Setup.exe`. The Setup downloads the code from GitHub's `main`, so
push to `main` for teammates to get it (new installs and the Update button).

## Where things are

| | |
|---|---|
| `desktop/` | the server (`python -m desktop --window`), the Claude Code runner, approvals, settings, library, updates |
| `desktop/web/` | the app page (React + Vite); `CONTRACT.md` explains its parts |
| `desktop/assets/` | the icon (`make_icon.py` draws it) |
| `install.ps1`, `installer/` | install / update script and the Setup |
| `%LOCALAPPDATA%\OpenMontageDesktop` | the app's own data: chats, cards, keys, settings, downloaded films |
| `projects/` | each video's files |

## Working on the page

```bash
cd desktop/web
npm run dev            # http://localhost:5173/?mock  (sample data: no app, no paid turns)
npm run build          # typecheck + build into desktop/ui/dist
python tests/shots.py  # screenshots of every screen at three widths (Git Bash: MSYS_NO_PATHCONV=1)
```

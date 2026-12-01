# AI Director (the OpenMontage desktop app)

AI Director makes videos with OpenMontage by driving **your own** Claude Code: you describe the video,
pick a look, and approve each step. It runs on your PC; nothing is hosted for anyone else.

## Install on a teammate's PC (Windows)

**Easiest:** download **[AI-Director-Setup.exe](https://github.com/s0pheap/ai-director/releases/latest/download/AI-Director-Setup.exe)**
(GitHub builds it on every push to `main`: `.github/workflows/desktop.yml`) and double-click it. If Windows says
"Windows protected your PC" (the Setup isn't signed): **More info > Run anyway**. It needs no administrator
rights. It is about 240 MB: Python 3.12 (with the app's packages), Node.js, ffmpeg and Git are inside, so
the PC needs nothing installed first (they go in `%LOCALAPPDATA%\Programs\AI Director\runtime`; the app
puts them first on its PATH). A window shows the install; it takes a few minutes. It:

- downloads the code into `%LOCALAPPDATA%\Programs\AI Director\app` (internet needed; updates stay small)
- installs the Python packages, builds the app page, installs Remotion and the Lemo-Opuscar style library
- puts **AI Director** on the desktop and in the Start menu
- ends with a summary of what is OK, added or missing; if it fails, it says what went wrong and what to
  install, keeps the window open, and writes `%LOCALAPPDATA%\OpenMontageDesktop\install.log`. No
  shortcut is left behind for an app that did not install: run the Setup again, it continues.

**Without the Setup:** from a copy of this repo, run
`powershell -ExecutionPolicy Bypass -File install.ps1` (same steps; the code stays where it is).

**First start:** the Setup page shows what is still missing (Claude Code and signing in to it, the
Lemo-Opuscar library). Then add provider keys in **Settings > Provider keys**: BAZE, ElevenLabs, and
on the lab network the **Lab voice** card: the narration server's address and key (`VOXCPM_TTS_URL`,
`VOXCPM_TTS_API_KEY`) and the aligner's own address and key (`VOXCPM_ALIGN_URL`, `VOXCPM_ALIGN_API_KEY`);
`VOXCPM_ALIGN_TAU` (a pass mark for word scores) is optional, and so are `VOXCPM_VOICE` (empty: the
team voice, sopheap) and `VOXCPM_REFERENCE_AUDIO_PATH` (empty: the team voice clip the Setup installs;
`none`: no cloning).

**From the team:** you get a `.env` file (keys and addresses) and the voice clip (`.wav`) privately, not
through GitHub. **Settings > Import / export > Choose files…** and pick both.
Keys stay on that PC, in the app's private store; the agent never sees them.

## Update

**Settings > Updates** (the sidebar also says "Update available") > **Update now**. The app closes, a
window runs `install.ps1` (pull, packages, page build), and AI Director opens again. Projects, keys and
settings stay. It won't update while a video is being made, or when that copy has its own code changes.

## Uninstall

Windows Settings > Apps > **AI Director** > Uninstall. It asks whether to also delete your projects,
the downloaded code, your saved keys and settings (default: keep them).

## Build the Setup

```powershell
winget install --id JRSoftware.InnoSetup -e --scope user     # once
powershell -ExecutionPolicy Bypass -File installer\build.ps1     # the Setup installs the code from main
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -NoRuntime   # small Setup without the programs
```

`installer\fetch-runtime.ps1` (run by `build.ps1`) downloads the programs into `installer\runtime`
(kept out of git) and installs the app's Python packages into that Python; `-RefreshRuntime` downloads
them again. Installed copies pick up new Python packages through the Update button (pip adds them);
GitHub rebuilds the Setup whenever
`requirements*.txt`, `desktop/`, `installer/` or `install.ps1` change on `main`.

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

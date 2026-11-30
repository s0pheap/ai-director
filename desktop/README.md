# AI Director (the OpenMontage desktop app)

AI Director makes videos with OpenMontage by driving **your own** Claude Code: you describe the video,
pick a look, and approve each step. It runs on your PC; nothing is hosted for anyone else.

## Install on a teammate's PC (Windows)

**Easiest:** run `AI Director Setup.exe` (build it with `installer\build.ps1`, see below). It needs no
administrator rights. A window shows the install; it takes several minutes the first time. It:

- installs what's missing with winget: Git, Python 3.12, Node.js, ffmpeg
- downloads the code into `%LOCALAPPDATA%\Programs\AI Director\app`
- installs the Python packages, builds the app page, installs Remotion and the Lemo-Opuscar style library
- puts **AI Director** on the desktop and in the Start menu

**Without the Setup:** from a copy of this repo, run
`powershell -ExecutionPolicy Bypass -File install.ps1` (same steps; the code stays where it is).

**First start:** the Setup page shows what is still missing (Claude Code and signing in to it, the
Lemo-Opuscar library). Then add provider keys in **Settings > Provider keys**: BAZE, ElevenLabs, and
on the lab network the **Lab voice** card: the narration server's address and key (`VOXCPM_TTS_URL`,
`VOXCPM_TTS_API_KEY`) and the aligner's own address and key (`VOXCPM_ALIGN_URL`, `VOXCPM_ALIGN_API_KEY`);
`VOXCPM_ALIGN_TAU` (a pass mark for word scores) is optional, and so are `VOXCPM_VOICE` (empty: the
team voice, sopheap) and `VOXCPM_REFERENCE_AUDIO_PATH` (empty: the team voice clip the Setup installs;
`none`: no cloning). Put the team clip at `installeroiceeference.wav` before building the Setup;
it is kept out of git because the repo is public.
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
powershell -ExecutionPolicy Bypass -File installer\build.ps1                 # code from feat/desktop-runner
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Branch main    # once the app is merged to main
```

Output: `installer\Output\AI Director Setup.exe`. The Setup downloads the code from GitHub, so the
branch it names must be pushed.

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

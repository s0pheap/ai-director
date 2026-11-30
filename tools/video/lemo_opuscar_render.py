"""Lemo-Opuscar bridge: style discovery and rendering through an external library.

Lemo-Opuscar (https://github.com/lemomo-ai/lemo-opuscar, by Lemomo / LemoLab) is a
library of film styles made entirely in code. Its code is MIT, but its docs
(every STYLE.md, DIRECTOR.md, ...) are CC BY-NC 4.0 with an extra permission to
use them for making your own films. OpenMontage therefore never vendors the
library: the user installs it separately and this tool points at that install
(``LEMO_OPUSCAR_HOME``, default ``~/lemo-opuscar``, the same variable the
library's own ``setup.sh`` uses).

The film itself is a project folder with an ``index.html`` that follows the
Lemo-Opuscar page contract (``window.READY``, ``window.render(t)``,
``window.DUR``). This tool runs the library's renderer over that page.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from tools.base_tool import (
    BaseTool,
    Determinism,
    ExecutionMode,
    ResourceProfile,
    ToolResult,
    ToolRuntime,
    ToolStability,
    ToolStatus,
    ToolTier,
)

ENV_VAR = "LEMO_OPUSCAR_HOME"
DEFAULT_HOME = Path.home() / "lemo-opuscar"
UPSTREAM = "https://github.com/lemomo-ai/lemo-opuscar"
CREDIT = f"Lemo-Opuscar by Lemomo (LemoLab), {UPSTREAM}"

_RENDER_TIMEOUT = 6 * 60 * 60
_STEP_TIMEOUT = 30 * 60


def find_library() -> Path | None:
    """Return the Lemo-Opuscar library root, or None when it is not installed."""
    configured = os.environ.get(ENV_VAR)
    candidates = [Path(configured).expanduser()] if configured else [DEFAULT_HOME]
    for candidate in candidates:
        if (candidate / "core" / "render" / "video.mjs").is_file() and (candidate / "styles").is_dir():
            return candidate.resolve()
    return None


def library_python(lib: Path) -> Path | None:
    """The library's own virtualenv Python (created by ``setup.sh deps``)."""
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        candidate = lib / rel
        if candidate.is_file():
            return candidate
    return None


def find_sh() -> str | None:
    """A POSIX shell for ``mux.sh`` (Git Bash on Windows)."""
    return shutil.which("sh") or shutil.which("bash")


def load_styles(lib: Path) -> list[dict[str, Any]]:
    """Read every ``styles/<slug>/style.json`` into a compact catalog."""
    styles: list[dict[str, Any]] = []
    for meta in sorted((lib / "styles").glob("*/style.json")):
        if meta.parent.name.startswith(("_", ".")):  # styles/_template is the library's blank, not a style
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        slug = data.get("slug") or meta.parent.name
        styles.append({
            "slug": slug,
            "name": data.get("en") or slug,
            "name_cn": data.get("cn"),
            "category": data.get("category_en"),
            "uses": list(data.get("uses") or []),
            "line": data.get("line"),
            "needs": list(data.get("needs") or []),
            "demo_duration_seconds": data.get("dur"),
        })
    return styles


def load_user_styles() -> Path | None:
    """The user's own saved styles (``~/lemo-my-styles``), if any."""
    folder = Path.home() / "lemo-my-styles"
    return folder if (folder / "README.md").is_file() else None


class LemoOpuscarRender(BaseTool):
    name = "lemo_opuscar_render"
    version = "0.1.0"
    tier = ToolTier.CORE
    capability = "video_post"
    provider = "lemo_opuscar"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.DETERMINISTIC
    runtime = ToolRuntime.LOCAL
    dependencies = ["cmd:node", "cmd:ffmpeg"]
    install_instructions = (
        f"Install Lemo-Opuscar outside the OpenMontage repo: git clone {UPSTREAM} ~/lemo-opuscar "
        "(or set LEMO_OPUSCAR_HOME), then run `sh plugin/skills/lemo-opuscar/scripts/setup.sh deps` "
        "inside it (add `voice` / `music` for Kokoro narration and sampled instruments). "
        "Needs Node.js >= 20 and FFmpeg. Read its LICENSE: code MIT, docs CC BY-NC 4.0 "
        "with permission to use them for your own films."
    )
    agent_skills: list[str] = []
    capabilities = [
        "list_styles", "style_info", "review_stills", "export_events",
        "reading_time_check", "render_video", "mux_master",
    ]
    supports = {
        "styles_catalog": True,
        "deterministic_frames": True,
        "loudness_mastering": True,
        "film_grain": True,
        "custom_size": True,
    }
    best_for = [
        "Films in one of the Lemo-Opuscar code-made styles (99 looks: chalkboard, neon tubes, watercolor, ...)",
        "Rendering a page that follows the Lemo-Opuscar contract (window.render(t)) to MP4",
        "Mastering a picture + mix to -14 LUFS with the library's mux",
    ]
    not_good_for = ["Stock cut/asset compositions (use video_compose)", "Generating images or video clips"]
    input_schema = {
        "type": "object",
        "required": ["operation"],
        "properties": {
            "operation": {
                "type": "string",
                "enum": ["doctor", "list_styles", "style_info", "stills", "events", "readcheck",
                         "tts", "mix", "render"],
            },
            "lines_path": {"type": "string", "description": "tts: lines.json [{id, text, voice?, speed?, lang?}]."},
            "voices_dir": {"type": "string", "description": "tts: output folder for <id>.wav + dur.json."},
            "script": {"type": "string", "description": "mix: project-local Python script (default <project>/mix.py)."},
            "style": {"type": "string", "description": "Style slug (style_info)."},
            "category": {"type": "string", "description": "Filter list_styles by category (substring)."},
            "query": {"type": "string", "description": "Filter list_styles by name / use / line (substring)."},
            "project_dir": {"type": "string", "description": "Folder holding the film's index.html."},
            "times": {"type": "array", "items": {"type": "number"}, "description": "Still times in seconds."},
            "range": {"type": "string", "description": "Still range a:b:step."},
            "fps": {"type": "integer", "minimum": 1, "maximum": 120, "default": 24},
            "workers": {"type": "integer", "minimum": 1, "maximum": 6, "default": 3},
            "size": {"type": "string", "pattern": "^[0-9]+x[0-9]+$", "description": "WxH, even numbers."},
            "audio_path": {"type": "string", "description": "Final mix WAV; when set, render also muxes and masters."},
            "grain": {"type": "number", "minimum": 0, "default": 2},
            "output_path": {"type": "string", "description": "Final MP4 path."},
        },
    }
    output_schema = {"type": "object"}
    artifact_schema = {"artifact": "render_report"}
    resource_profile = ResourceProfile(cpu_cores=4, ram_mb=4096, vram_mb=0, disk_mb=4000)
    idempotency_key_fields = ["operation", "project_dir", "fps", "size", "audio_path", "grain"]
    side_effects = ["writes stills, events.json, or MP4 files under the project folder or output_path"]
    user_visible_verification = [
        "Review stills before the full render",
        "Run readcheck when the page exposes window.TEXTS",
        "Watch the mastered MP4 and check the printed loudness",
    ]
    quality_score = 0.9

    # ------------------------------------------------------------------
    def get_status(self) -> ToolStatus:
        if find_library() and shutil.which("node") and shutil.which("ffmpeg"):
            return ToolStatus.AVAILABLE
        return ToolStatus.UNAVAILABLE

    def estimate_runtime(self, inputs: dict[str, Any]) -> float:
        return 1800.0 if inputs.get("operation") == "render" else 30.0

    # ------------------------------------------------------------------
    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        started = time.time()
        lib = find_library()
        if lib is None:
            return ToolResult(success=False, error="Lemo-Opuscar library not found. " + self.install_instructions)
        operation = str(inputs.get("operation") or "")
        handlers = {
            "doctor": self._doctor,
            "list_styles": self._list_styles,
            "style_info": self._style_info,
            "stills": self._stills,
            "events": self._events,
            "readcheck": self._readcheck,
            "tts": self._tts,
            "mix": self._mix,
            "render": self._render,
        }
        handler = handlers.get(operation)
        if handler is None:
            return ToolResult(success=False, error=f"Unknown operation {operation!r}. Use one of {sorted(handlers)}.")
        result = handler(lib, inputs)
        result.duration_seconds = round(time.time() - started, 3)
        return result

    # ------------------------------------------------------------------
    def _doctor(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        py = library_python(lib)
        checks = {
            "library": str(lib),
            "node": shutil.which("node"),
            "ffmpeg": shutil.which("ffmpeg"),
            "sh_for_mux": find_sh(),
            "node_modules": (lib / "node_modules" / "playwright-core").is_dir(),
            "library_python": str(py) if py else None,
            "kokoro_model": any((lib / "core" / "tts").glob("*.onnx")) or (lib / "models").is_dir(),
            "user_styles": str(load_user_styles()) if load_user_styles() else None,
        }
        missing = [k for k in ("node", "ffmpeg", "sh_for_mux", "node_modules", "library_python") if not checks[k]]
        hint = (
            "Run `sh plugin/skills/lemo-opuscar/scripts/setup.sh deps` inside the library." if missing else ""
        )
        return ToolResult(success=not missing, data={"checks": checks, "missing": missing, "hint": hint},
                          error=("Missing: " + ", ".join(missing) + ". " + hint) if missing else None)

    def _list_styles(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        styles = load_styles(lib)
        category = str(inputs.get("category") or "").lower()
        query = str(inputs.get("query") or "").lower()
        if category:
            styles = [s for s in styles if category in str(s.get("category") or "").lower()]
        if query:
            def hit(s: dict[str, Any]) -> bool:
                hay = " ".join([s["slug"], str(s.get("name")), str(s.get("line")), " ".join(s["uses"])]).lower()
                return query in hay
            styles = [s for s in styles if hit(s)]
        user = load_user_styles()
        return ToolResult(success=True, data={
            "library": str(lib),
            "count": len(styles),
            "styles": styles,
            "user_styles_readme": str(user / "README.md") if user else None,
        })

    def _style_info(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        slug = str(inputs.get("style") or "").strip()
        if not slug:
            return ToolResult(success=False, error="style is required for style_info")
        folder = lib / "styles" / slug
        if not (folder / "STYLE.md").is_file():
            known = [s["slug"] for s in load_styles(lib)]
            close = [k for k in known if slug.lower() in k or k in slug.lower()][:5]
            return ToolResult(success=False, error=f"No style {slug!r} in {lib / 'styles'}. Close matches: {close}")
        meta = {}
        try:
            meta = json.loads((folder / "style.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass

        def opt(p: Path) -> str | None:
            return str(p) if p.exists() else None

        return ToolResult(success=True, data={
            "slug": slug,
            "meta": meta,
            "read_first": [str(lib / "AGENTS.md"), str(lib / "DIRECTOR.md"), str(folder / "STYLE.md")],
            "read_when_building": [str(lib / "TECHNIQUE.md"), str(lib / "core" / "README.md")],
            "demo_md": opt(folder / "DEMO.md"),
            "demo_dir": opt(folder / "demo"),
            "poster": opt(folder / "poster.jpg"),
            "rule": "Write the treatment before opening DEMO.md or demo/ (library AGENTS.md).",
        })

    # ------------------------------------------------------------------
    def _project(self, inputs: dict[str, Any]) -> tuple[Path | None, ToolResult | None]:
        raw = inputs.get("project_dir")
        if not raw:
            return None, ToolResult(success=False, error="project_dir is required")
        project = Path(raw).expanduser().resolve()
        if not (project / "index.html").is_file():
            return None, ToolResult(success=False, error=f"No index.html in {project}")
        return project, None

    def _page_args(self, inputs: dict[str, Any]) -> list[str]:
        args: list[str] = []
        if inputs.get("size"):
            args += ["--size", str(inputs["size"])]
        return args

    def _run(self, cmd: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)

    @staticmethod
    def _tail(text: str, n: int = 3000) -> str:
        return (text or "")[-n:]

    def _stills(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        project, err = self._project(inputs)
        if err:
            return err
        times = [str(t) for t in inputs.get("times") or []]
        cmd = ["node", str(lib / "core/render/still.mjs"), str(project), *times]
        if inputs.get("range"):
            cmd += ["--range", str(inputs["range"])]
        if not times and not inputs.get("range"):
            return ToolResult(success=False, error="stills needs times or range")
        cmd += self._page_args(inputs)
        proc = self._run(cmd, lib, _STEP_TIMEOUT)
        stills = sorted(str(p) for p in (project / "stills").glob("*.jpg")) if (project / "stills").is_dir() else []
        return ToolResult(success=proc.returncode == 0, artifacts=stills,
                          data={"stills": stills, "log": self._tail(proc.stdout + proc.stderr)},
                          error=None if proc.returncode == 0 else f"still.mjs exit {proc.returncode}")

    def _events(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        project, err = self._project(inputs)
        if err:
            return err
        out = project / "events.json"
        proc = self._run(["node", str(lib / "core/render/events.mjs"), str(project), "--out", str(out),
                          *self._page_args(inputs)], lib, _STEP_TIMEOUT)
        return ToolResult(success=proc.returncode == 0, artifacts=[str(out)] if out.is_file() else [],
                          data={"events_path": str(out), "log": self._tail(proc.stdout + proc.stderr)},
                          error=None if proc.returncode == 0 else f"events.mjs exit {proc.returncode}")

    def _readcheck(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        project, err = self._project(inputs)
        if err:
            return err
        proc = self._run(["node", str(lib / "core/render/readcheck.mjs"), str(project), *self._page_args(inputs)],
                         lib, _STEP_TIMEOUT)
        verdict = {0: "pass", 1: "too_short", 2: "not_checkable"}.get(proc.returncode, "error")
        return ToolResult(success=proc.returncode == 0,
                          data={"verdict": verdict, "log": self._tail(proc.stdout + proc.stderr)},
                          error=None if proc.returncode == 0 else f"readcheck: {verdict}")

    def _lib_python(self, lib: Path) -> tuple[Path | None, ToolResult | None]:
        py = library_python(lib)
        if py is None:
            return None, ToolResult(success=False, error=(
                "Library virtualenv missing. Run `sh plugin/skills/lemo-opuscar/scripts/setup.sh deps` "
                "inside the library (add `voice` for Kokoro, `music` for plucked strings)."))
        return py, None

    def _tts(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        """Kokoro (offline) narration via the library's core/tts/tts.py."""
        py, err = self._lib_python(lib)
        if err:
            return err
        lines = inputs.get("lines_path")
        out_dir = inputs.get("voices_dir")
        if not lines or not out_dir:
            return ToolResult(success=False, error="tts needs lines_path and voices_dir")
        lines_p = Path(lines).expanduser().resolve()
        out_p = Path(out_dir).expanduser().resolve()
        if not lines_p.is_file():
            return ToolResult(success=False, error=f"lines_path not found: {lines_p}")
        out_p.mkdir(parents=True, exist_ok=True)
        proc = self._run([str(py), str(lib / "core/tts/tts.py"), str(lines_p), str(out_p)], lib, _STEP_TIMEOUT)
        wavs = sorted(str(p) for p in out_p.glob("*.wav"))
        dur = out_p / "dur.json"
        return ToolResult(success=proc.returncode == 0, artifacts=wavs, data={
            "voices_dir": str(out_p), "dur_json": str(dur) if dur.is_file() else None,
            "provider": "kokoro (via Lemo-Opuscar core/tts)", "log": self._tail(proc.stdout + proc.stderr),
        }, error=None if proc.returncode == 0 else f"tts.py exit {proc.returncode}")

    def _mix(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        """Run the film's own mix script with the library's Python and LIB set."""
        project, err = self._project(inputs)
        if err:
            return err
        py, err = self._lib_python(lib)
        if err:
            return err
        script = Path(inputs.get("script") or project / "mix.py").expanduser().resolve()
        if not script.is_file():
            return ToolResult(success=False, error=f"mix script not found: {script}")
        try:
            script.relative_to(project)
        except ValueError:
            return ToolResult(success=False, error="mix script must live inside project_dir")
        env = {**os.environ, "LIB": str(lib)}
        proc = subprocess.run([str(py), str(script)], cwd=str(lib), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=_STEP_TIMEOUT, env=env)
        mix = project / "out" / "mix.wav"
        return ToolResult(success=proc.returncode == 0, artifacts=[str(mix)] if mix.is_file() else [],
                          data={"mix_path": str(mix) if mix.is_file() else None,
                                "log": self._tail(proc.stdout + proc.stderr)},
                          error=None if proc.returncode == 0 else f"mix script exit {proc.returncode}")

    def _render(self, lib: Path, inputs: dict[str, Any]) -> ToolResult:
        project, err = self._project(inputs)
        if err:
            return err
        fps = int(inputs.get("fps") or 24)
        workers = int(inputs.get("workers") or 3)
        output = Path(inputs.get("output_path") or project / "out" / "film.mp4").expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        audio = inputs.get("audio_path")
        picture = output.with_name(output.stem + ".picture.mp4") if audio else output

        cmd = ["node", str(lib / "core/render/video.mjs"), str(project), "--fps", str(fps),
               "--workers", str(workers), "--out", str(picture), *self._page_args(inputs)]
        proc = self._run(cmd, lib, _RENDER_TIMEOUT)
        log = proc.stdout + proc.stderr
        if proc.returncode != 0 or not picture.is_file():
            return ToolResult(success=False, data={"log": self._tail(log)},
                              error=f"video.mjs exit {proc.returncode}")

        mastered = False
        if audio:
            audio_path = Path(audio).expanduser().resolve()
            if not audio_path.is_file():
                return ToolResult(success=False, error=f"audio_path not found: {audio_path}")
            sh = find_sh()
            if not sh:
                return ToolResult(success=False, artifacts=[str(picture)],
                                  error="No sh/bash on PATH for mux.sh (install Git for Windows).")
            grain = inputs.get("grain", 2)
            mux = self._run([sh, str(lib / "core/render/mux.sh"), str(picture), str(audio_path), str(output),
                             str(fps), str(grain)], lib, _STEP_TIMEOUT)
            log += mux.stdout + mux.stderr
            if mux.returncode != 0 or not output.is_file():
                return ToolResult(success=False, artifacts=[str(picture)], data={"log": self._tail(log)},
                                  error=f"mux.sh exit {mux.returncode}")
            mastered = True
            picture.unlink(missing_ok=True)

        return ToolResult(success=True, artifacts=[str(output)], data={
            "output_path": str(output),
            "render_runtime": "opuscar",
            "fps": fps,
            "size": inputs.get("size") or "1920x1080",
            "mastered": mastered,
            "provenance": {"engine": CREDIT, "library_path": str(lib), "python": sys.version.split()[0]},
            "log": self._tail(log),
        })

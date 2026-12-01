"""The Setup and Settings pages' API.

    GET  /api/setup                 the first-run checks (?fresh=1 to check again now)
    POST /api/setup/run             {"action"}: run one fixed fix (in the background, or a window to type in)
    GET  /api/jobs/{name}           a background fix or update: its step, status and last lines
    GET  /api/settings              provider fields from .env.example + whether each is set, app settings
    POST /api/settings/keys         {"changes": {NAME: value | null}}: set or clear provider settings
    POST /api/settings/app          {name: value}: the app's own settings
    POST /api/settings/check        {"key"}: test one provider setting (free checks only)
    POST /api/settings/import       {"text"}: take the values of a .env file the person picked;
                                    no body: the values the project's own .env has
    POST /api/settings/voice-clip   (a .wav body): the team voice clip the Lab voice clones
    POST /api/settings/export       write the stored settings into the repo .env (for terminal use)
    GET  /api/tools                 the tool list: what is ready, what each setting unlocks
    POST /api/tools/refresh         rebuild it now

No route ever returns a stored key: only whether it is set and its last four characters.
"""

from __future__ import annotations

import io
import os
import threading
import wave
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import Body, FastAPI, HTTPException, Request

from desktop import REPO_ROOT, appsettings, envspec, secrets, setup, toolcache


def add_settings_routes(app: FastAPI, worker, state_root: Path,
                        on_app_settings: Callable[[dict[str, Any]], None]) -> None:
    state_root = Path(state_root)
    cache: dict[str, Any] = {"at": 0.0, "data": None}
    lock = threading.Lock()

    def setup_summary(fresh: bool) -> dict[str, Any]:
        with lock:
            if fresh or cache["data"] is None or time.monotonic() - cache["at"] > 60:
                cache["data"], cache["at"] = setup.summary(state_root), time.monotonic()
            return cache["data"]

    @app.get("/api/setup")
    def get_setup(fresh: bool = False) -> dict[str, Any]:
        return setup_summary(fresh)

    @app.post("/api/setup/run")
    def run_fix(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return setup.run_action(str(body.get("action") or ""), state_root)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/jobs/{name}")
    def job_status(name: str) -> dict[str, Any]:
        """A background fix or update: running / done / failed, its step and last lines."""
        from desktop import jobs

        found = jobs.status(name)
        if found is None:
            raise HTTPException(404, "no such job")
        return found

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        sections = envspec.sections()
        fields = {f["key"]: f for s in sections for f in s["fields"]}
        return {"sections": sections, "status": secrets.status(fields, state_root),
                "app": appsettings.load(state_root), "app_fields": appsettings.describe(),
                "env_file_exists": secrets.env_file(REPO_ROOT).is_file(),
                "stored_count": len(secrets.read(state_root)),
                "voice_clip": voice_clip_info()}

    def voice_clip_path() -> Path:
        return state_root / "voice" / "reference.wav"  # where voxcpm_tts looks (tools/audio/voxcpm_tts.team_clip)

    def voice_clip_info() -> dict[str, Any] | None:
        try:
            with wave.open(str(voice_clip_path()), "rb") as w:
                return {"seconds": round(w.getnframes() / w.getframerate(), 2)}
        except (OSError, wave.Error, EOFError, ZeroDivisionError):
            return None

    @app.post("/api/settings/voice-clip")
    async def post_voice_clip(request: Request) -> dict[str, Any]:
        """The team voice clip (a .wav someone sent): the Lab voice clones it by default."""
        data = await request.body()
        if len(data) > 20_000_000:
            raise HTTPException(400, "That clip is too big: use 3-15 seconds of speech.")
        try:
            with wave.open(io.BytesIO(data), "rb") as w:
                seconds = w.getnframes() / w.getframerate()
        except (wave.Error, EOFError, ZeroDivisionError) as exc:
            raise HTTPException(400, "That isn't a .wav file the app can read (use 16-bit PCM WAV).") from exc
        if not 2 <= seconds <= 30:
            raise HTTPException(400, f"The clip is {seconds:.1f} s: use 3-15 seconds of one person speaking.")
        path = voice_clip_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return {"ok": True, "voice_clip": {"seconds": round(seconds, 2)}}

    def changed() -> None:
        worker.refresh_tools()  # new keys unlock tools: rebuild the list (and the allow list) now
        with lock:
            cache["data"] = None

    @app.post("/api/settings/keys")
    def post_keys(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        changes = body.get("changes")
        if not isinstance(changes, dict) or not changes or len(changes) > 100:
            raise HTTPException(400, "changes must be an object of setting names to values")
        try:
            secrets.write(changes, envspec.keys(), state_root)
        except secrets.SecretError as exc:
            raise HTTPException(400, str(exc)) from exc
        changed()
        fields = envspec.fields()
        return {"ok": True, "status": {k: v for k, v in secrets.status(fields, state_root).items() if k in changes}}

    @app.post("/api/settings/app")
    def post_app(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            saved = appsettings.save(body, state_root)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        on_app_settings(saved)
        return {"ok": True, "app": saved}

    @app.post("/api/settings/check")
    def post_check(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        key = str(body.get("key") or "")
        if key not in envspec.keys():
            raise HTTPException(400, "not a setting in .env.example")
        return setup.check_key(key, state_root)

    @app.post("/api/settings/import")
    def post_import(body: dict[str, Any] | None = Body(None)) -> dict[str, Any]:
        text = (body or {}).get("text")
        if text is None:  # the project's own .env
            names = secrets.import_env(envspec.keys(), REPO_ROOT, state_root)
            result: dict[str, Any] = {"imported": names, "unknown": [], "missing_files": []}
        else:  # a .env file the person picked
            if not isinstance(text, str) or len(text) > 200_000:
                raise HTTPException(400, "that doesn't look like a .env file")
            try:
                result = secrets.import_text(text, envspec.fields(), state_root)
            except secrets.SecretError as exc:
                raise HTTPException(400, str(exc)) from exc
        if result["imported"]:
            changed()
        return {"ok": True, **result}

    @app.post("/api/settings/export")
    def post_export() -> dict[str, Any]:
        return {"ok": True, "exported": secrets.export_env(REPO_ROOT, state_root), "path": str(secrets.env_file())}

    @app.get("/api/tools")
    def get_tools() -> dict[str, Any]:
        data = toolcache.load(state_root / "tools.json") or {}
        every = data.get("all") or []
        unlocks: dict[str, list[dict[str, Any]]] = {}
        for tool in every:
            for key in tool.get("needs_env") or []:
                unlocks.setdefault(key, []).append({"name": tool["name"], "available": tool.get("available")})
        return {"built": data.get("built"), "building": toolcache.building(),
                "available": sum(1 for t in every if t.get("available")), "total": len(every),
                "unlocks": unlocks, "errors": data.get("errors") or []}

    @app.post("/api/tools/refresh")
    def refresh_tools() -> dict[str, Any]:
        changed()
        return {"ok": True}

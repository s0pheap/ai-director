"""OpenMontage Desktop server (prototype): chat, cards and the Backlot board in one page.

Binds 127.0.0.1 only and rejects other Host headers (same rule as Backlot).
"""

from __future__ import annotations

import asyncio
import os
import shutil
import stat
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from desktop import REPO_ROOT, STATE_DIR, appsettings
from desktop.runner import PROJECT_ID, Limits, ProjectSession, Worker, auth_status
from desktop import attachments, library, scene_draft, timeline
from desktop.board_routes import add_board_routes
from desktop.settings_routes import add_settings_routes
from desktop.update_routes import add_update_routes

UI_DIR = Path(__file__).resolve().parent / "ui"
DIST_DIR = UI_DIR / "dist"


def _remove_tree(folder: Path) -> None:
    """rmtree that also clears read-only files (Windows) and never follows a link out of the folder."""
    def retry(func, path, _exc):
        os.chmod(path, stat.S_IWRITE)
        func(path)

    if folder.is_symlink():
        folder.unlink()
    elif folder.is_dir():
        if sys.version_info >= (3, 12):
            shutil.rmtree(folder, onexc=retry)
        else:  # Python 3.10 / 3.11
            shutil.rmtree(folder, onerror=retry)


class Registry:
    def __init__(self, state_root: Path, worker: Worker, projects_dir: Path | None = None):
        self.state_root = state_root
        self.worker = worker
        self.projects_dir = projects_dir or REPO_ROOT / "projects"
        self._sessions: dict[str, ProjectSession] = {}
        self._lock = threading.Lock()

    def get(self, project: str) -> ProjectSession:
        if not PROJECT_ID.match(project):
            raise HTTPException(400, "project id: lowercase letters, digits and dashes, 2-63 chars")
        with self._lock:
            if project not in self._sessions:
                self._sessions[project] = ProjectSession(project, self.state_root)
            return self._sessions[project]

    def projects(self) -> list[dict[str, Any]]:
        names: set[str] = set()
        sessions = self.state_root / "sessions"
        if sessions.is_dir():  # a chat that never started (only looked at) is not a project
            names |= {p.name for p in sessions.iterdir() if p.is_dir() and (p / "events.jsonl").is_file()}
        projects_dir = self.projects_dir
        if projects_dir.is_dir():
            names |= {p.name for p in projects_dir.iterdir() if p.is_dir() and PROJECT_ID.match(p.name)}
        out = []
        for name in sorted(names):
            session = self.get(name)
            meta = session.meta()
            out.append({"id": name, "busy": self.worker.busy(name), "has_session": bool(meta.get("started")),
                        "pending": len(session.inbox.pending()),
                        "has_files": (projects_dir / name).is_dir()})
        return out

    def delete(self, project: str) -> dict[str, Any]:
        """Remove a project from this PC: its folder under projects/ and the app's chat, cards and
        approvals for it. Refused while a turn is queued or running for it."""
        if not PROJECT_ID.match(project):
            raise HTTPException(400, "project id: lowercase letters, digits and dashes, 2-63 chars")
        if self.worker.busy(project):
            raise HTTPException(409, "The agent is working on this project: stop it first, then delete.")
        files = self.projects_dir / project
        chat = self.state_root / "sessions" / project
        if not files.exists() and not chat.exists():
            raise HTTPException(404, f"unknown project: {project}")
        with self._lock:
            self._sessions.pop(project, None)
            try:
                _remove_tree(files)
                _remove_tree(chat)
            except OSError as exc:
                raise HTTPException(409, f"Could not delete everything (a file may be open in another program): {exc}") from exc
        try:
            from backlot.server import _invalidate_summary

            _invalidate_summary(project)
        except Exception:  # noqa: BLE001 - only a cache
            pass
        return {"ok": True, "deleted": project}


def create_app(state_root: Path = STATE_DIR, model: str | None = None,
               limits: Limits | None = None, worker: Worker | None = None,
               show_window: Callable[[], None] | None = None,
               attention: Callable[[str, str], None] | None = None) -> FastAPI:
    """``model`` / ``limits`` override the saved app settings for this run (command-line flags)."""
    state_root = Path(state_root)
    saved = appsettings.load(state_root)
    worker = worker or Worker(state_root)

    def use(app_settings: dict[str, Any]) -> None:
        worker.apply_settings(limits=limits or appsettings.limits(app_settings),
                              model=model or app_settings["model"] or None,
                              server_env=appsettings.server_env(app_settings))

    use(saved)

    @asynccontextmanager
    async def lifespan(_app):
        await hub.start()
        yield
        await hub.stop()
        worker.shutdown()  # stop a running turn (and everything it started) when the app closes

    app = FastAPI(title="AI Director", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def same_app_only(request, call_next):
        # Writes must carry a custom header. A web page on another site can't send one without a
        # CORS preflight, which this server never approves, so it can't press buttons here.
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-openmontage") != "1":
            return JSONResponse({"detail": "missing X-OpenMontage header"}, status_code=403)
        return await call_next(request)

    registry = Registry(state_root, worker)
    draft_lock = threading.Lock()
    app.state.worker = worker
    add_settings_routes(app, worker, state_root, use)
    hub = add_board_routes(app, state_root)
    add_update_routes(app, worker)

    @app.post("/api/window/show")
    def window_show() -> dict[str, Any]:
        """A second start asks this one to show its window instead of opening another copy."""
        if show_window:
            show_window()
        return {"ok": bool(show_window)}

    @app.post("/api/window/attention")
    def window_attention(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """The page saw a new question or approval while the window is in the background: a Windows
        notification and a flashing taskbar button, so the person knows the agent waits for them."""
        title = str(body.get("title") or "AI Director needs you")[:64]
        text = str(body.get("text") or "")[:200]
        if attention:
            attention(title, text)
        return {"ok": bool(attention)}

    @app.get("/")
    def index() -> FileResponse:
        # The built page (desktop/web -> desktop/ui/dist); the old single-file page until it is built.
        built = DIST_DIR / "index.html"
        return FileResponse(built if built.is_file() else UI_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    if (DIST_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST_DIR / "assets"), name="assets")

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        return {"auth": auth_status(), "app": appsettings.load(state_root)}

    @app.get("/api/projects")
    def projects() -> list[dict[str, Any]]:
        return registry.projects()

    @app.delete("/api/projects/{project}")
    def delete_project(project: str) -> dict[str, Any]:
        return registry.delete(project)

    @app.get("/api/projects/{project}/state")
    def state(project: str) -> dict[str, Any]:
        session = registry.get(project)
        return {"id": project, "busy": worker.busy(project), "meta": session.meta()}

    @app.get("/api/projects/{project}/events")
    def events(project: str, after: int = 0) -> list[dict[str, Any]]:
        return registry.get(project).events(after)

    @app.get("/api/projects/{project}/pending")
    def pending(project: str) -> list[dict[str, Any]]:
        return registry.get(project).inbox.pending()

    @app.post("/api/projects/{project}/send")
    def send(project: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        session = registry.get(project)
        auth = auth_status(worker.claude)
        if auth["loggedIn"] is False:  # None (couldn't tell) lets the turn run and report
            raise HTTPException(409, auth["message"])
        try:
            context, shown = "", None
            look = body.get("look")
            if look is not None:
                if not isinstance(look, dict):
                    raise HTTPException(400, "look must be an object")
                try:
                    context = library.look_instruction(look, project, state_root) if look.get("kind") != "agent" else                         "The person did not pick a look: propose two or three that fit (OpenMontage playbooks or Lemo-Opuscar styles) and ask."
                except library.LibraryError as exc:
                    raise HTTPException(400, str(exc)) from exc
                shown = {"look": {"kind": str(look.get("kind")), "id": str(look.get("id") or ""),
                                  "name": str(look.get("name") or "")[:120]}}
            files = body.get("attachments") or []
            if files:
                try:
                    said, names = attachments.instruction(project, project_dir(project), files)
                except attachments.AttachmentError as exc:
                    raise HTTPException(400, str(exc)) from exc
                context = "\n\n".join(part for part in (context, said) if part)
                shown = {**(shown or {}), "attachments": names}
            text = str(body.get("text") or "").strip() or ("(See the attached files.)" if files else "")
            turn = worker.submit(session, text, context, shown)
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True, "turn": turn.id}

    def project_dir(project: str) -> Path:
        if not PROJECT_ID.match(project):
            raise HTTPException(400, "bad project id")
        return registry.projects_dir / project

    @app.post("/api/projects/{project}/attachments")
    async def attach(project: str, request: Request, name: str) -> dict[str, Any]:
        """One file for the next message (raw body), saved in projects/<project>/inputs/."""
        too_big = HTTPException(413, f"a file can be at most {attachments.MAX_SIZE // (1024 * 1024)} MB")
        if int(request.headers.get("content-length") or 0) > attachments.MAX_SIZE:
            raise too_big
        folder = project_dir(project)
        try:
            final = await asyncio.to_thread(attachments.target, folder, name)
        except attachments.AttachmentError as exc:
            raise HTTPException(400, str(exc)) from exc
        part = final.with_name(final.name + ".part")
        size = 0
        try:
            with open(part, "wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > attachments.MAX_SIZE:
                        raise too_big
                    await asyncio.to_thread(out.write, chunk)
            if not size:
                raise HTTPException(400, "that file is empty")
            return await asyncio.to_thread(attachments.finish, folder, part, final)
        except attachments.AttachmentError as exc:
            raise HTTPException(400, str(exc)) from exc
        finally:
            part.unlink(missing_ok=True)

    @app.delete("/api/projects/{project}/attachments")
    def detach(project: str, path: str) -> dict[str, Any]:
        """Take back a file attached but not sent yet."""
        try:
            attachments.remove(project_dir(project), path)
        except attachments.AttachmentError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True}

    # Scene changes from the Timeline tab: kept as a draft, then sent as one message (desktop/scene_draft.py)
    def scenes_of(project: str, render: str | None) -> dict[str, Any]:
        folder = project_dir(project)
        if not folder.is_dir():
            raise HTTPException(404, f"unknown project: {project}")
        return timeline.build(folder, render)

    @app.get("/api/projects/{project}/scene-draft")
    def get_scene_draft(project: str, render: str | None = None) -> dict[str, Any]:
        shown = scenes_of(project, render)
        return {"draft": scene_draft.view(shown, scene_draft.load(registry.get(project).dir))}

    @app.put("/api/projects/{project}/scene-draft")
    def put_scene_draft(project: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        render = body.get("render")
        shown = scenes_of(project, render if isinstance(render, str) else None)
        if (shown["render"] or {}).get("path") != render:
            raise HTTPException(409, "The video is different now: the agent changed it. Look at the new one first.")
        with draft_lock:
            try:
                draft = scene_draft.save(registry.get(project).dir, shown, body.get("ids"), body.get("scenes"))
            except scene_draft.DraftError as exc:
                raise HTTPException(409, str(exc)) from exc
        return {"draft": scene_draft.view(shown, draft)}

    @app.delete("/api/projects/{project}/scene-draft")
    def delete_scene_draft(project: str) -> dict[str, Any]:
        scene_draft.clear(registry.get(project).dir)
        return {"ok": True}

    @app.post("/api/projects/{project}/scene-draft/send")
    def send_scene_draft(project: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Send the draft as the person read it: ``rev`` is the version the page showed them."""
        session = registry.get(project)
        with draft_lock:  # a second click finds no draft
            saved = scene_draft.load(session.dir)
            if saved is None:
                raise HTTPException(409, "There are no changes to send.")
            shown = scenes_of(project, saved["render"])
            draft = scene_draft.view(shown, saved)
            if draft is None or draft["state"] != "here" or draft["rev"] != body.get("rev"):
                raise HTTPException(409, "The video or your changes are different now. Look at them again before you send.")
            if draft["problem"]:
                raise HTTPException(409, draft["problem"])
            auth = auth_status(worker.claude)
            if auth["loggedIn"] is False:
                raise HTTPException(409, auth["message"])
            try:
                about = sound_mixer().for_agent(project_dir(project), saved["render"], shown["renders"])
                turn = worker.submit(session, draft["message"], "\n\n".join(x for x in (scene_draft.context(shown, saved), about) if x))
            except (RuntimeError, ValueError) as exc:
                raise HTTPException(409, str(exc)) from exc
            scene_draft.clear(session.dir)
        return {"ok": True, "turn": turn.id}

    # How loud the voice, the music and the rest are: made here, without the agent (desktop/sound.py)
    def sound_mixer():
        from desktop import sound  # numpy, only when it is needed

        return sound

    def sound_of(project: str, body: dict[str, Any]) -> tuple[str, dict[str, float], dict[str, Any]]:
        """The video to start from, the levels the shown one has, and the sounds that can be told apart."""
        sound = sound_mixer()
        render = body.get("render")
        shown = scenes_of(project, render if isinstance(render, str) else None)
        if not shown["render"] or shown["render"]["path"] != render:
            raise HTTPException(409, "That video is not there any more. Look at the new one first.")
        source, levels = sound.origin(project_dir(project), render, shown["renders"])
        if source != render:
            shown = scenes_of(project, source)
        try:
            return source, levels, sound.open_layers(project_dir(project), registry.get(project).dir / "sound", shown)
        except sound.SoundError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/projects/{project}/sound")
    def open_sound(project: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        source, levels, info = sound_of(project, body)
        sound = sound_mixer()
        return {**info, "from": source, "levels": {n: v for n, v in levels.items() if n in info["audible"]},
                "scale": sound.SCALE, "min": sound.MIN_DB, "max": sound.MAX_DB}

    @app.get("/api/projects/{project}/sound/{key}.wav")
    def sound_layers(project: str, key: str) -> FileResponse:
        path = sound_mixer().layer_file(registry.get(project).dir / "sound", key)
        if path is None:
            raise HTTPException(404, "no such sound")
        return FileResponse(path, media_type="audio/wav")

    @app.post("/api/projects/{project}/sound/save")
    def save_sound(project: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """A new video next to the one it starts from. ``key`` is what the person listened to."""
        if worker.busy(project):
            raise HTTPException(409, "The agent is working on this project. Save when it is done.")
        source, _, info = sound_of(project, body)
        if info["key"] != body.get("key"):
            raise HTTPException(409, "The video is different now: the agent changed it. Open the volume again.")
        sound = sound_mixer()
        try:
            return {"path": sound.save(project_dir(project), registry.get(project).dir / "sound", source, info, body.get("levels"))}
        except sound.SoundError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/projects/{project}/stop")
    def stop(project: str) -> dict[str, Any]:
        registry.get(project)
        return {"stopped": worker.cancel(project)}

    @app.post("/api/projects/{project}/answer/{request_id}")
    def answer(project: str, request_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        session = registry.get(project)
        request = session.inbox.get(request_id)
        if request is None:
            raise HTTPException(404, "no such open request")
        notes = body.get("notes")
        if notes is not None and (not isinstance(notes, str) or len(notes) > 2000):
            raise HTTPException(400, "notes must be text, at most 2000 characters")
        kind = request.get("kind")
        if kind == "question":
            text = body.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 2000:
                raise HTTPException(400, "an answer must be text, 1-2000 characters")
            clean = {"text": text.strip()}
        elif kind == "permission":
            decision = body.get("decision")
            if decision not in ("allow", "always", "deny"):
                raise HTTPException(400, "decision must be allow, always or deny")
            if decision == "always" and not (request.get("card") or {}).get("can_always"):
                raise HTTPException(400, "this can only be allowed once")
            clean = {"decision": decision, "notes": (notes or "")[:500]}
        elif kind == "checkpoint":
            status = body.get("status")
            if status not in ("approved", "approved_with_changes", "changes_requested"):
                raise HTTPException(400, "status must be approved, approved_with_changes or changes_requested")
            if status != "approved" and not (notes or "").strip():
                raise HTTPException(400, "say what to change")
            clean = {"status": status, "notes": notes or ""}
        else:
            raise HTTPException(400, "unknown request")
        if not session.inbox.answer(request_id, clean):
            raise HTTPException(409, "already answered, or nobody is waiting any more")
        return {"ok": True}

    @app.get("/api/projects/{project}/approvals")
    def approvals(project: str) -> dict[str, Any]:
        return {"rules": registry.get(project).approvals.rules()}

    @app.delete("/api/projects/{project}/approvals")
    def reset_approvals(project: str) -> dict[str, Any]:
        registry.get(project).approvals.forget()
        return {"ok": True}

    return app

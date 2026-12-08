"""The production board, media, the style library and live updates, for the desktop page.

The board data comes from Backlot's read-only layer (``backlot.state``: stages, script, scene
storyboard, assets, cost, renders, all derived from ``projects/<id>/``). Backlot's own pages and
server are not used.

    GET  /api/board                          every project, summarised (poster, stage, live)
    GET  /api/projects/{id}/board            one project's full board
    GET  /media/{id}/{path}                  a project file (video seeking works: range requests)
    GET  /thumb/{id}/{path}?w=&t=            a cached JPEG thumbnail (images; a video's frame at t seconds)
    GET  /api/projects/{id}/timeline?render= scenes, captions, voice and music placed in time (desktop/timeline.py)
    GET  /api/projects/{id}/peaks?path=      a sound or video file's waveform
    GET  /api/projects/{id}/export/captions.srt?path=&render=   a caption track as a file to save
    GET  /api/projects/{id}/export/script.md?render=            the scenes, times and words as a file to save
    GET  /api/stream                         Server-Sent Events: {"type": "files"|"chat"|"cards", "project"}

    GET  /api/library                        Lemo-Opuscar styles, OpenMontage playbooks, channel videos, references
    POST /api/library/sync                   read the YouTube channel feeds again
    GET  /api/library/lemo/{slug}/poster     the style's poster from the local install
    GET  /api/library/lemo/{slug}/subtitles   (WebVTT)
    POST /api/library/lemo/{slug}/film       download the demo film once (progress in /api/library)
    GET  /api/library/lemo/{slug}/film       play it
    POST /api/library/youtube/{vid}/style    {"style": "om:<slug>" | "lemo:<slug>" | null}
    POST /api/library/references/youtube     {"url", "name"?}
    POST /api/library/references/upload?name=<file name>   the raw video as the body
    GET  /api/library/references/{id}/video
    POST /api/library/references/{id}        {"saved": bool} | {"remove": true}
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from desktop import REPO_ROOT, library, timeline

PROJECTS_DIR = REPO_ROOT / "projects"
HEARTBEAT_S = 15
_IGNORE = {"node_modules", ".git", "__pycache__", ".cache"}


class Hub:
    """Fan-out of change notices to every open page (each page has one queue)."""

    def __init__(self):
        self._queues: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._queues.discard(q)

    def publish(self, notice: dict[str, Any]) -> None:
        for q in list(self._queues):
            with suppress(asyncio.QueueFull):
                q.put_nowait(notice)


def classify(path: str, projects: Path, sessions: Path) -> dict[str, Any] | None:
    """A changed file -> what the page should refetch (None: nothing it shows)."""
    norm = os.path.normcase(os.path.normpath(path))
    for root, kind in ((projects, "files"), (sessions, "chat")):
        base = os.path.normcase(str(root))
        if not norm.startswith(base + os.sep):
            continue
        parts = norm[len(base) + 1:].replace("\\", "/").split("/")
        if not parts[0] or _IGNORE.intersection(parts):
            return None
        if kind == "chat":
            if len(parts) > 1 and parts[1] == "inbox":
                kind = "cards"
            elif parts[-1] != "events.jsonl":
                return None
        return {"type": kind, "project": parts[0]}
    return None


def add_board_routes(app: FastAPI, state_root: Path, projects_dir: Path = PROJECTS_DIR) -> Hub:
    from backlot.server import _cached_summaries, _invalidate_summary, _safe_project_dir, _thumbnail_for
    from backlot.state import load_board_state

    state_root = Path(state_root)
    sessions = state_root / "sessions"
    hub = Hub()

    async def watch() -> None:
        try:
            from watchfiles import awatch
        except ImportError:  # the page falls back to polling
            return
        roots = [p for p in (projects_dir, sessions) if p.is_dir()]
        if not roots:
            return
        async for changes in awatch(*roots, recursive=True, step=300):
            seen = set()
            for _change, path in changes:
                notice = classify(path, projects_dir, sessions)
                if notice and (key := (notice["type"], notice["project"])) not in seen:
                    seen.add(key)
                    if notice["type"] == "files":
                        _invalidate_summary(notice["project"])
                    hub.publish(notice)

    async def start() -> None:
        sessions.mkdir(parents=True, exist_ok=True)
        hub.task = asyncio.create_task(watch())

    async def stop() -> None:
        task = getattr(hub, "task", None)
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    hub.start, hub.stop = start, stop  # the server's lifespan calls these

    # ------------------------------------------------------------------ board
    @app.get("/api/board")
    async def board_list() -> list[dict[str, Any]]:
        return await asyncio.to_thread(_cached_summaries)

    @app.get("/api/projects/{project}/board")
    async def board(project: str) -> dict[str, Any]:
        project_dir = _safe_project_dir(project)
        return await asyncio.to_thread(load_board_state, project_dir)

    def project_file(project: str, file_path: str) -> Path:
        """A file of the project. Review cards name files as the agent wrote them: from the project
        folder ("renders/a.png"), from the repo ("projects/<id>/renders/a.png") or with the full path."""
        project_dir = _safe_project_dir(project).resolve()
        found = None
        for base in (project_dir, REPO_ROOT):
            target = (base / file_path).resolve()
            try:
                target.relative_to(project_dir)
            except ValueError:
                continue
            if target.is_file():
                return target
            found = found or target
        if found is None:
            raise HTTPException(403, "path escapes project")
        raise HTTPException(404, "file not found")

    @app.get("/media/{project}/{file_path:path}")
    async def media(project: str, file_path: str) -> FileResponse:
        return FileResponse(project_file(project, file_path))

    @app.get("/thumb/{project}/{file_path:path}")
    async def thumb(project: str, file_path: str, w: int = 640, t: float = Query(1.5, ge=0, le=86400)) -> FileResponse:
        target = project_file(project, file_path)
        cached = await asyncio.to_thread(_thumbnail_for, target, min((320, 640, 960), key=lambda x: abs(x - w)), t)
        if cached is None:
            if target.suffix.lower() in {".mp4", ".webm", ".mov", ".mkv"}:
                raise HTTPException(404, "no poster frame")
            return FileResponse(target)
        return FileResponse(cached, media_type="image/jpeg")

    # ------------------------------------------------------------------ timeline
    @app.get("/api/projects/{project}/timeline")
    def get_timeline(project: str, render: str | None = None) -> dict[str, Any]:
        return timeline.build(_safe_project_dir(project), render)

    @app.get("/api/projects/{project}/peaks")
    def get_peaks(project: str, path: str) -> dict[str, Any]:
        target = project_file(project, path)
        if target.suffix.lower() not in timeline.AUDIO_EXT | timeline.VIDEO_EXT:
            raise HTTPException(400, "not a sound or video file")
        try:
            return timeline.peaks(target)
        except (OSError, RuntimeError) as exc:
            raise HTTPException(503, f"could not read the sound: {exc}") from exc

    @app.get("/api/projects/{project}/export/{name}")
    def export(project: str, name: str, path: str | None = None, render: str | None = None) -> Response:
        if name not in ("captions.srt", "script.md"):
            raise HTTPException(404, "no such export")
        data = timeline.build(_safe_project_dir(project), render)
        text = timeline.captions_srt(data, path) if name == "captions.srt" else timeline.script_md(data)
        if text is None:
            raise HTTPException(404, "nothing to export yet")
        return Response(text.encode("utf-8"), media_type="application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{project}-{name}')}"})

    # ------------------------------------------------------------------ live updates
    @app.get("/api/stream")
    async def stream(request: Request) -> StreamingResponse:
        async def events():
            q = hub.subscribe()
            try:
                yield "data: " + json.dumps({"type": "hello"}) + "\n\n"
                while not await request.is_disconnected():
                    try:
                        notice = await asyncio.wait_for(q.get(), timeout=HEARTBEAT_S)
                    except asyncio.TimeoutError:
                        yield ": heartbeat\n\n"
                        continue
                    batch = {json.dumps(notice, sort_keys=True)}
                    while not q.empty():
                        batch.add(json.dumps(q.get_nowait(), sort_keys=True))
                    for item in sorted(batch):
                        yield f"data: {item}\n\n"
            finally:
                hub.unsubscribe(q)

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ------------------------------------------------------------------ style library
    sync_state: dict[str, Any] = {"running": False, "last": None}
    sync_lock = threading.Lock()

    def fail(exc: library.LibraryError):
        raise HTTPException(400, str(exc)) from exc

    @app.get("/api/library")
    async def get_library() -> dict[str, Any]:
        data = await asyncio.to_thread(library.items, state_root)
        return {**data, "sync": sync_state}

    @app.post("/api/library/sync")
    def sync() -> dict[str, Any]:
        with sync_lock:
            if sync_state["running"]:
                return sync_state
            sync_state["running"] = True
        try:
            sync_state["last"] = library.sync_youtube(state_root)
        finally:
            sync_state["running"] = False
        return sync_state

    @app.get("/api/library/lemo/{slug}/{kind}")
    def lemo_file(slug: str, kind: str) -> FileResponse:
        if kind == "film":
            path = library.film_file(slug, state_root)
            if not path:
                raise HTTPException(404, "not downloaded yet")
            return FileResponse(path, media_type="video/mp4")
        path = library.lemo_file(slug, kind)
        if not path:
            raise HTTPException(404, "not in the installed library")
        if kind == "poster":
            return FileResponse(path, media_type="image/jpeg")
        # the player's <track> needs WebVTT; the library ships .srt
        return Response(library.srt_to_vtt(path.read_text(encoding="utf-8-sig", errors="replace")),
                        media_type="text/vtt; charset=utf-8")

    @app.post("/api/library/lemo/{slug}/film")
    def lemo_download(slug: str) -> dict[str, Any]:
        try:
            return library.download_film(slug, state_root)
        except library.LibraryError as exc:
            fail(exc)

    @app.post("/api/library/youtube/{video_id}/style")
    def tag(video_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            library.tag_video(video_id, body.get("style"), state_root)
        except library.LibraryError as exc:
            fail(exc)
        return {"ok": True}

    @app.post("/api/library/references/youtube")
    def add_youtube(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            return library.add_youtube_reference(str(body.get("url") or ""), str(body.get("name") or ""), state_root)
        except library.LibraryError as exc:
            fail(exc)

    @app.post("/api/library/references/upload")
    async def upload(request: Request, name: str) -> dict[str, Any]:
        if int(request.headers.get("content-length") or 0) > library.MAX_UPLOAD:
            raise HTTPException(413, "reference videos can be at most 2 GB")
        try:
            part = library.upload_target(name, state_root)
        except library.LibraryError as exc:
            fail(exc)
        size = 0
        try:
            with open(part, "wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > library.MAX_UPLOAD:
                        raise HTTPException(413, "reference videos can be at most 2 GB")
                    await asyncio.to_thread(out.write, chunk)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        try:
            return await asyncio.to_thread(library.finish_upload, name, part, size, state_root)
        except library.LibraryError as exc:
            fail(exc)

    @app.get("/api/library/references/{ref_id}/video")
    def reference_video(ref_id: str) -> FileResponse:
        path = library.reference_file(ref_id, state_root)
        if not path:
            raise HTTPException(404, "no such uploaded reference")
        return FileResponse(path)

    @app.post("/api/library/references/{ref_id}")
    def update_reference(ref_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            library.update_reference(ref_id, saved=body.get("saved"), remove=bool(body.get("remove")),
                                     state_dir=state_root)
        except library.LibraryError as exc:
            fail(exc)
        return {"ok": True}

    app.state.hub = hub
    return hub

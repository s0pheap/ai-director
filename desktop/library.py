"""The style library: every look a production can start from.

Four sources, one list (``items``):

- **Lemo-Opuscar** styles, read in place from the library installed on this PC
  (``styles/<slug>/style.json`` and ``poster.jpg``). The demo films are not part of the install:
  the first time someone plays one it is downloaded once from the library's GitHub release
  (CC BY 4.0) into ``<state>/films/<slug>.mp4`` and played from there.
- **OpenMontage** style playbooks from ``styles/*.yaml`` (name, mood, pace, palette).
- **YouTube**: the videos of the channels in ``CHANNELS`` (only ``@OpenMontage`` for now), read
  from YouTube's public feed (no key). The feed lists the newest 15; each sync adds new ones to
  ``<state>/library.json``, so the list keeps growing. A video can be tagged with the style it shows.
- **References** the team added: an uploaded video (kept in ``<state>/references/``) or a YouTube
  link. The agent studies a reference and writes a style for that project.

Nothing here runs a command or reads a key; network calls go only to the fixed URLs below.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterator

from desktop import REPO_ROOT, STATE_DIR
from desktop.inbox import _write_atomic

CHANNELS = ["@OpenMontage"]
PROJECTS_DIR = REPO_ROOT / "projects"
FILM_URL = "https://github.com/lemomo-ai/lemo-opuscar/releases/download/films/{slug}.mp4"
LEMO_CREDIT = "Lemo-Opuscar by Lemomo (LemoLab) · demo films CC BY 4.0"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) OpenMontageDesktop"
TIMEOUT_S = 20
MAX_UPLOAD = 2 * 1024**3
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
REF_ID = re.compile(r"^ref-[0-9a-f]{12}$")
_YT_LINK = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})")
_NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
       "m": "http://search.yahoo.com/mrss/"}
_lock = threading.Lock()
_downloads: dict[str, dict[str, Any]] = {}  # slug -> {"done", "total", "error"}


class LibraryError(ValueError):
    """Bad input, shown to the person."""


def _path(state_dir: Path | None) -> Path:
    return Path(state_dir or STATE_DIR) / "library.json"


def _load(state_dir: Path | None) -> dict[str, Any]:
    try:
        data = json.loads(_path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    data.setdefault("channels", {})
    data.setdefault("youtube", {})
    data.setdefault("references", [])
    return data


def _get(url: str, limit: int = 4 * 1024**2) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 - fixed https URLs
        return response.read(limit)


# --------------------------------------------------------------------------- Lemo-Opuscar
def lemo_home() -> Path | None:
    from tools.video.lemo_opuscar_render import find_library

    return find_library()


def films_dir(state_dir: Path | None = None) -> Path:
    return Path(state_dir or STATE_DIR) / "films"


def lemo_styles(state_dir: Path | None = None) -> list[dict[str, Any]]:
    lib = lemo_home()
    if not lib:
        return []
    from tools.video.lemo_opuscar_render import load_styles

    out = []
    for style in load_styles(lib):
        slug = style["slug"]
        if not SLUG.match(slug):
            continue
        folder = lib / "styles" / slug
        try:
            raw = json.loads((folder / "style.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        film = films_dir(state_dir) / f"{slug}.mp4"
        out.append({
            "id": f"lemo:{slug}", "source": "lemo", "slug": slug, "name": style["name"],
            "category": style.get("category"), "line": style.get("line"), "uses": style.get("uses") or [],
            "needs": style.get("needs") or [], "film_title": raw.get("film"),
            "duration_s": style.get("demo_duration_seconds"), "frame_s": raw.get("frame_sec"),
            "poster": (folder / "poster.jpg").is_file(), "subtitles": (folder / f"{slug}.srt").is_file(),
            "film_cached": film.is_file(), "download": _downloads.get(slug), "credit": LEMO_CREDIT,
        })
    return out


def srt_to_vtt(srt: str) -> str:
    """SubRip to WebVTT: a header, and '.' instead of ',' in the timestamps."""
    body = re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", srt.replace("\r\n", "\n").strip())
    return "WEBVTT\n\n" + body + "\n"


def lemo_file(slug: str, kind: str) -> Path | None:
    """The poster or subtitles of an installed style (only those two files, only valid slugs)."""
    lib = lemo_home()
    if not lib or not SLUG.match(slug) or kind not in ("poster", "subtitles"):
        return None
    path = lib / "styles" / slug / ("poster.jpg" if kind == "poster" else f"{slug}.srt")
    return path if path.is_file() else None


def film_file(slug: str, state_dir: Path | None = None) -> Path | None:
    path = films_dir(state_dir) / f"{slug}.mp4"
    return path if SLUG.match(slug) and path.is_file() else None


def download_film(slug: str, state_dir: Path | None = None) -> dict[str, Any]:
    """Start downloading one style's demo film (once). Only styles installed on this PC."""
    if not SLUG.match(slug) or not any(s["slug"] == slug for s in lemo_styles(state_dir)):
        raise LibraryError("not a style in the installed Lemo-Opuscar library")
    if film_file(slug, state_dir):
        return {"cached": True}
    with _lock:
        state = _downloads.get(slug)
        if state and not state.get("error") and not state.get("finished"):
            return state
        state = _downloads[slug] = {"done": 0, "total": None, "error": None, "finished": False}
    threading.Thread(target=_fetch_film, args=(slug, Path(state_dir or STATE_DIR), state), daemon=True,
                     name=f"film-{slug}").start()
    return state


def _fetch_film(slug: str, state_dir: Path, state: dict[str, Any]) -> None:
    target = films_dir(state_dir) / f"{slug}.mp4"
    part = target.with_suffix(f".{uuid.uuid4().hex[:6]}.part")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(FILM_URL.format(slug=slug), headers={"User-Agent": UA})
        with urllib.request.urlopen(request, timeout=60) as response, open(part, "wb") as out:  # noqa: S310
            state["total"] = int(response.headers.get("Content-Length") or 0) or None
            while chunk := response.read(1024 * 256):
                out.write(chunk)
                state["done"] += len(chunk)
                if state["done"] > 1024**3:
                    raise LibraryError("demo film larger than 1 GB")
        os.replace(part, target)
    except Exception as exc:  # noqa: BLE001 - reported to the page
        state["error"] = str(exc)[:200]
    finally:
        part.unlink(missing_ok=True)
        state["finished"] = True


# --------------------------------------------------------------------------- OpenMontage playbooks
def _title(name: str) -> str:
    return name.replace("-", " ").title() if re.match(r"^[a-z0-9-]+$", name) else name


def openmontage_styles() -> list[dict[str, Any]]:
    import yaml

    out = []
    for path in sorted([*(REPO_ROOT / "styles").glob("*.yaml"), *(REPO_ROOT / "styles" / "custom").glob("*.yaml")]):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001 - one bad playbook never hides the others
            continue
        ident = data.get("identity") or {}
        palette = (data.get("visual_language") or {}).get("color_palette") or {}
        colours = []
        for key in ("primary", "accent", "background"):
            value = palette.get(key)
            colours += value if isinstance(value, list) else [value] if isinstance(value, str) else []
        out.append({
            "id": f"om:{path.stem}", "source": "openmontage", "slug": path.stem,
            "name": _title(str(ident.get("name") or path.stem)),
            "mood": ident.get("mood"), "pace": ident.get("pace"), "best_for": ident.get("best_for"),
            "palette": [c for c in colours if isinstance(c, str) and re.match(r"^#[0-9A-Fa-f]{3,8}$", c)][:6],
        })
    return out


# --------------------------------------------------------------------------- YouTube channels
def _channel_id(handle: str, data: dict[str, Any]) -> str:
    known = data["channels"].get(handle, {}).get("id")
    if known:
        return known
    page = _get(f"https://www.youtube.com/{handle}").decode("utf-8", "replace")
    match = re.search(r'"(?:externalId|channelId)":"(UC[A-Za-z0-9_-]{22})"', page) or \
        re.search(r'youtube\.com/channel/(UC[A-Za-z0-9_-]{22})', page)
    if not match:
        raise LibraryError(f"could not find the channel {handle}")
    return match.group(1)


def parse_feed(xml: bytes, channel: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml)  # noqa: S314 - YouTube's own feed
    videos = []
    for entry in root.findall("a:entry", _NS):
        vid = (entry.findtext("yt:videoId", default="", namespaces=_NS) or "").strip()
        if not YT_ID.match(vid):
            continue
        description = entry.findtext("m:group/m:description", default="", namespaces=_NS) or ""
        videos.append({"video_id": vid, "title": (entry.findtext("a:title", default="", namespaces=_NS) or "")[:200],
                       "description": description[:600], "published": entry.findtext("a:published", default="", namespaces=_NS),
                       "channel": channel})
    return videos


def sync_youtube(state_dir: Path | None = None) -> dict[str, Any]:
    with _lock:
        data = _load(state_dir)
    added, errors = 0, []
    for handle in CHANNELS:
        try:
            cid = _channel_id(handle, data)
            videos = parse_feed(_get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"), handle)
        except Exception as exc:  # noqa: BLE001 - offline, YouTube changed: say so, keep the old list
            errors.append(f"{handle}: {str(exc)[:160]}")
            continue
        with _lock:
            data = _load(state_dir)
            data["channels"][handle] = {"id": cid, "synced": time.time()}
            for video in videos:
                old = data["youtube"].get(video["video_id"])
                added += old is None
                data["youtube"][video["video_id"]] = {**(old or {}), **video}
            _write_atomic(_path(state_dir), data)
    return {"added": added, "errors": errors, "synced": time.time()}


def youtube_videos(state_dir: Path | None = None) -> list[dict[str, Any]]:
    data = _load(state_dir)
    out = [{"id": f"yt:{v['video_id']}", "source": "youtube", **v,
            "thumb": f"https://i.ytimg.com/vi/{v['video_id']}/hqdefault.jpg",
            "url": f"https://www.youtube.com/watch?v={v['video_id']}"} for v in data["youtube"].values()]
    return sorted(out, key=lambda v: v.get("published") or "", reverse=True)


def tag_video(video_id: str, style: str | None, state_dir: Path | None = None) -> None:
    """Say which style a channel video shows (an ``om:`` or ``lemo:`` id), or clear it."""
    if not YT_ID.match(video_id):
        raise LibraryError("bad video id")
    if style and not re.match(r"^(om|lemo):[a-z0-9][a-z0-9_-]{0,63}$", style):
        raise LibraryError("style must be an om:<slug> or lemo:<slug> id")
    with _lock:
        data = _load(state_dir)
        if video_id not in data["youtube"]:
            raise LibraryError("not a synced video")
        data["youtube"][video_id]["style"] = style or None
        _write_atomic(_path(state_dir), data)


# --------------------------------------------------------------------------- references
def references_dir(state_dir: Path | None = None) -> Path:
    return Path(state_dir or STATE_DIR) / "references"


def youtube_id(link: str) -> str | None:
    match = _YT_LINK.search(link or "")
    return match.group(1) if match else None


def _add_reference(entry: dict[str, Any], state_dir: Path | None) -> dict[str, Any]:
    with _lock:
        data = _load(state_dir)
        data["references"] = [r for r in data["references"] if r.get("video_id") != entry.get("video_id")
                              or not entry.get("video_id")]
        data["references"].insert(0, entry)
        _write_atomic(_path(state_dir), data)
    return entry


def add_youtube_reference(link: str, name: str = "", state_dir: Path | None = None) -> dict[str, Any]:
    vid = youtube_id(link)
    if not vid:
        raise LibraryError("That doesn't look like a YouTube video link.")
    return _add_reference({"id": f"ref-{uuid.uuid4().hex[:12]}", "kind": "youtube", "video_id": vid,
                           "name": (name or f"YouTube {vid}")[:120], "added": time.time(), "saved": False,
                           "url": f"https://www.youtube.com/watch?v={vid}"}, state_dir)


def upload_target(filename: str, state_dir: Path | None = None) -> Path:
    """Where an upload is written while it arrives (checks the file type first)."""
    ext = Path(filename or "").suffix.lower()
    if ext not in VIDEO_EXT:
        raise LibraryError(f"upload a video file ({', '.join(sorted(VIDEO_EXT))})")
    folder = references_dir(state_dir)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"ref-{uuid.uuid4().hex[:12]}{ext}.part"


def finish_upload(filename: str, part: Path, size: int, state_dir: Path | None = None) -> dict[str, Any]:
    try:
        if size == 0:
            raise LibraryError("the file is empty")
        if size > MAX_UPLOAD:
            raise LibraryError("reference videos can be at most 2 GB")
        target = part.with_suffix("")  # drop .part
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    clean = re.sub(r"[^\w .()-]", "_", Path(filename).name)[:120]
    return _add_reference({"id": target.stem, "kind": "upload", "file": target.name, "name": clean, "size": size,
                           "added": time.time(), "saved": False}, state_dir)


def add_upload(filename: str, chunks: Iterator[bytes], state_dir: Path | None = None) -> dict[str, Any]:
    """Store an uploaded reference video from an iterator of bytes."""
    part, size = upload_target(filename, state_dir), 0
    try:
        with open(part, "wb") as out:
            for chunk in chunks:
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise LibraryError("reference videos can be at most 2 GB")
                out.write(chunk)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return finish_upload(filename, part, size, state_dir)


def references(state_dir: Path | None = None) -> list[dict[str, Any]]:
    return [{**r, "source": "reference"} for r in _load(state_dir)["references"]]


def reference(ref_id: str, state_dir: Path | None = None) -> dict[str, Any] | None:
    if not REF_ID.match(ref_id or ""):
        return None
    return next((r for r in references(state_dir) if r["id"] == ref_id), None)


def reference_file(ref_id: str, state_dir: Path | None = None) -> Path | None:
    ref = reference(ref_id, state_dir)
    if not ref or ref.get("kind") != "upload":
        return None
    path = references_dir(state_dir) / ref["file"]
    return path if path.is_file() and path.parent == references_dir(state_dir) else None


def update_reference(ref_id: str, saved: bool | None = None, remove: bool = False,
                     state_dir: Path | None = None) -> None:
    if not REF_ID.match(ref_id or ""):
        raise LibraryError("bad reference id")
    with _lock:
        data = _load(state_dir)
        found = next((r for r in data["references"] if r["id"] == ref_id), None)
        if not found:
            raise LibraryError("no such reference")
        if remove:
            data["references"].remove(found)
            if found.get("kind") == "upload":
                (references_dir(state_dir) / found["file"]).unlink(missing_ok=True)
        elif saved is not None:
            found["saved"] = bool(saved)
        _write_atomic(_path(state_dir), data)


def copy_reference_to_project(ref_id: str, project_dir: Path, state_dir: Path | None = None) -> Path | None:
    """Put an uploaded reference inside the project, where the agent may read it."""
    source = reference_file(ref_id, state_dir)
    if not source:
        return None
    target = Path(project_dir) / "references" / source.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copy2(source, target)
    return target


# --------------------------------------------------------------------------- everything
def items(state_dir: Path | None = None) -> dict[str, Any]:
    data = _load(state_dir)
    lemo = lemo_styles(state_dir)
    return {"lemo": lemo, "lemo_installed": lemo_home() is not None, "openmontage": openmontage_styles(),
            "youtube": youtube_videos(state_dir), "references": references(state_dir),
            "channels": {h: data["channels"].get(h, {}) for h in CHANNELS}}


def look_instruction(look: dict[str, Any], project: str, state_dir: Path | None = None) -> str:
    """One paragraph for the agent: the look the person picked for this production."""
    kind, value = str(look.get("kind") or ""), str(look.get("id") or "")
    if kind == "lemo" and SLUG.match(value) and any(s["slug"] == value for s in lemo_styles(state_dir)):
        return (f"The person picked the Lemo-Opuscar style `{value}` for this film. Use the opuscar runtime "
                "(skills/creative/lemo-opuscar.md) and follow that style's rules.")
    if kind == "openmontage" and SLUG.match(value) and any(s["slug"] == value for s in openmontage_styles()):
        return f"The person picked the OpenMontage style playbook `{value}` (styles/). Use it for this production."
    if kind == "youtube" and YT_ID.match(value):
        tagged = _load(state_dir)["youtube"].get(value, {}).get("style")
        if tagged:
            return look_instruction({"kind": "lemo" if tagged.startswith("lemo:") else "openmontage",
                                     "id": tagged.split(":", 1)[1]}, project, state_dir)
        return (f"The person picked this OpenMontage channel video as the look: https://www.youtube.com/watch?v={value} . "
                "Match its look: pick the closest OpenMontage playbook or Lemo-Opuscar style, say which and why.")
    if kind == "reference":
        ref = reference(value, state_dir)
        if ref and ref.get("kind") == "upload":
            copied = copy_reference_to_project(value, PROJECTS_DIR / project, state_dir)
            if copied:
                rel = f"projects/{project}/references/{copied.name}"
                return (f"The person uploaded a reference video for the look: {rel} . Study it (frames, colour, type, "
                        "pacing, camera, sound), write a style for this project only, and show stills before rendering.")
        if ref and ref.get("kind") == "youtube":
            return (f"The person wants the look of this YouTube video: {ref['url']} . Study it if you can get it "
                    "(ask before downloading), write a style for this project only, and show stills before rendering.")
    raise LibraryError("unknown look")

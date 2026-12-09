"""One project's timeline for the page's Timeline tab: scenes, captions, voice and music, placed in time.

Everything is read from ``projects/<id>/``; nothing is written there. The finished video is the truth.
Scene times come from the edit (``edit_decisions``) when they add up to the video's length, else from
the scene plan. A plan is often written before the voice exists, so when its length differs from the
video the timeline says so (``matches: false``) instead of stretching the scenes to fit.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import wave
from array import array
from functools import lru_cache
from pathlib import Path
from typing import Any

VIDEO_EXT = {".mp4", ".webm", ".mov", ".mkv", ".m4v"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
CAPTION_EXT = {".srt", ".vtt"}
# where productions leave their caption files (research/ and other episodes' folders are not this video's)
CAPTION_DIRS = ("renders", "assets/subtitles", "assets", "opuscar", "hyperframes", "artifacts", ".")
STEMS = {"vo": "voice", "voice": "voice", "narration": "voice", "music": "music"}
PEAK_RATE = 8000          # samples per second read for a waveform
PEAKS_PER_S = 20
MAX_PEAKS = 12_000
MAX_CAPTION_BYTES = 2_000_000
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
_decode = threading.Semaphore(2)  # waveforms read at the same time


# ---------------------------------------------------------------- lengths and waveforms
def _key(path: Path) -> tuple[str, int, int]:
    st = path.stat()
    return str(path), st.st_mtime_ns, st.st_size


def _version(path: Path) -> int:
    """A number that changes when the file does (milliseconds: JavaScript keeps it exact)."""
    try:
        return path.stat().st_mtime_ns // 1_000_000
    except OSError:
        return 0


def duration_of(path: Path) -> float | None:
    """Length of a sound or video file in seconds (None when it can't be read)."""
    try:
        return _duration(*_key(path))
    except OSError:
        return None


@lru_cache(maxsize=512)
def _duration(path: str, _mtime: int, _size: int) -> float | None:
    if path.lower().endswith(".wav"):
        try:
            with wave.open(path) as w:
                if w.getframerate():
                    return round(w.getnframes() / w.getframerate(), 3)
        except (wave.Error, EOFError, OSError):
            pass  # float WAVs and the like: ffprobe reads them
    probe = shutil.which("ffprobe")
    if not probe:
        return None
    try:
        out = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW).stdout
        return round(float(out.strip()), 3)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def peaks(path: Path) -> dict[str, Any]:
    """The file's loudness over time for drawing: ``peaks`` are 0-100, ``per_second`` of them."""
    return _peaks(*_key(path))


@lru_cache(maxsize=128)
def _peaks(path: str, mtime: int, size: int) -> dict[str, Any]:
    length = _duration(path, mtime, size)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is missing")
    step = PEAK_RATE // PEAKS_PER_S
    if length and length * PEAKS_PER_S > MAX_PEAKS:
        step = int(length * PEAK_RATE / MAX_PEAKS) + 1
    values: list[int] = []
    with _decode:
        # stderr goes nowhere: a full pipe would stop ffmpeg while this reads stdout
        proc = subprocess.Popen(
            [ffmpeg, "-v", "quiet", "-nostdin", "-i", path, "-vn", "-ac", "1", "-ar", str(PEAK_RATE), "-f", "s16le", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        try:
            while chunk := proc.stdout.read(step * 2):
                samples = array("h", chunk[:len(chunk) // 2 * 2])
                if samples:
                    values.append(min(100, round(max(max(samples), -min(samples)) / 327.68)))
        finally:
            proc.stdout.close()
            proc.wait()
    # a silent film has no sound to draw: an empty list, not an error
    return {"duration": length, "per_second": PEAK_RATE / step, "peaks": values}


# ---------------------------------------------------------------- captions
_STAMP = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


def parse_captions(text: str) -> list[dict[str, Any]]:
    """SubRip or WebVTT text -> [{start, end, text}], in time order."""
    out = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip("\n").split("\n")
        for i, line in enumerate(lines):
            m = _STAMP.search(line)
            if not m:
                continue
            h1, m1, s1, f1, h2, m2, s2, f2 = m.groups()
            start = int(h1 or 0) * 3600 + int(m1) * 60 + int(s1) + int(f1.ljust(3, "0")) / 1000
            end = int(h2 or 0) * 3600 + int(m2) * 60 + int(s2) + int(f2.ljust(3, "0")) / 1000
            said = re.sub(r"<[^>]+>|\{\\[^}]*\}", "", " ".join(x.strip() for x in lines[i + 1:] if x.strip()))
            if said and end > start:
                out.append({"start": round(start, 3), "end": round(end, 3), "text": said})
            break
    return sorted(out, key=lambda c: c["start"])


def to_srt(items: list[dict[str, Any]]) -> str:
    def stamp(t: float) -> str:
        ms = round(max(0.0, t) * 1000)
        return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    return "\n".join(f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n" for i, c in enumerate(items, 1))


# ---------------------------------------------------------------- reading loose JSON
def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def _dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else []


def _text(v: Any) -> str | None:
    return v.strip() or None if isinstance(v, str) else None


def _near(a: float | None, b: float | None) -> bool:
    """Two lengths of the same video: within half a second, or 1% on long ones."""
    return a is not None and b is not None and abs(a - b) <= max(0.5, 0.01 * max(a, b))


def _name(cut_id: str) -> str:
    """"c03-lag" -> "Lag", "shot2" -> "Shot 2"."""
    words = re.sub(r"^[a-zA-Z]{1,2}\d+[-_]+", "", cut_id)
    words = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", re.sub(r"[-_]+", " ", words)).strip()
    return words[:1].upper() + words[1:]


# ---------------------------------------------------------------- scenes
def _cut_times(cuts: list[Any], length: float | None) -> list[tuple[str, float, float]] | None:
    """The main cuts as (id, start, end) on the video's clock, or None when they don't describe it.

    in/out mean two things in practice: the place on the finished video (one hand-made page cut into
    parts), or the part used of each source clip. Whichever adds up to the video's length is right."""
    spans = []
    for i, c in enumerate(cuts):
        c = _dict(c)
        if (c.get("layer") or "primary") != "primary":
            continue
        a, b = _num(c.get("in_seconds")), _num(c.get("out_seconds"))
        if a is None or b is None or b <= a:
            return None
        spans.append((str(c.get("id") or f"cut {i + 1}"), a, b, _num(c.get("speed")) or 1.0))
    if not spans:
        return None
    in_order = spans[0][1] <= 0.5 and all(y[1] >= x[2] - 0.05 for x, y in zip(spans, spans[1:]))
    if in_order and (length is None or _near(spans[-1][2], length)):
        return [(i, a, b) for i, a, b, _ in spans]
    placed, t = [], 0.0
    for i, a, b, speed in spans:
        placed.append((i, round(t, 3), round(t + (b - a) / speed, 3)))
        t += (b - a) / speed
    return placed if length is not None and _near(t, length) else None


def _scenes(state: dict[str, Any], length: float | None) -> dict[str, Any]:
    plan = [s for s in _list(_dict(state.get("storyboard")).get("scenes"))
            if _num(s.get("start_seconds")) is not None and (_num(s.get("end_seconds")) or 0) > s["start_seconds"]]
    planned = max((s["end_seconds"] for s in plan), default=None)
    cuts = _cut_times(_list(_dict(state["artifacts"].get("edit_decisions")).get("cuts")), length)

    def card(sid: str, start: float, end: float, scene: dict[str, Any] | None) -> dict[str, Any]:
        visual = _dict(scene and scene.get("visual"))
        return {
            "id": sid, "start": round(start, 3), "end": round(end, 3),
            "title": (_text(scene and scene.get("section_label")) or _text(scene and scene.get("description")) or _name(sid)),
            "description": _text(scene and scene.get("description")),
            "narration": _text(scene and scene.get("narration")),
            "framing": _text(scene and scene.get("framing")), "movement": _text(scene and scene.get("movement")),
            "visual": visual.get("path") if visual.get("exists") and visual.get("renderable") else None,
        }

    if cuts:
        by_id = {s["id"]: s for s in plan}
        same_clock = _near(planned, cuts[-1][2])

        def scene_for(sid: str, a: float, b: float) -> dict[str, Any] | None:
            if sid in by_id:
                return by_id[sid]
            if not same_clock:
                return None
            best = max(plan, key=lambda s: min(b, s["end_seconds"]) - max(a, s["start_seconds"]))
            return best if min(b, best["end_seconds"]) > max(a, best["start_seconds"]) else None

        return {"source": "edit", "matches": length is not None, "planned": planned,
                "scenes": [card(i, a, b, scene_for(i, a, b)) for i, a, b in cuts]}
    return {"source": "plan" if plan else None, "matches": _near(planned, length), "planned": planned,
            "scenes": [card(s["id"], s["start_seconds"], s["end_seconds"], s)
                       for s in sorted(plan, key=lambda s: s["start_seconds"])]}


# ---------------------------------------------------------------- caption files, voice and music
class _Files:
    """Paths named by the artifacts, resolved inside the project only."""

    def __init__(self, project_dir: Path, state: dict[str, Any]):
        from backlot.state import _asset_entry

        self.dir = project_dir
        self.root = project_dir.resolve()
        manifest = _dict(state["artifacts"].get("asset_manifest"))
        self.assets = [_asset_entry(project_dir, a) for a in _list(manifest.get("assets")) if isinstance(a, dict)
                       and isinstance(a.get("path"), str)]
        self.by_id = {str(a["id"]): a["path"] for a in self.assets if a["id"] is not None and a["exists"]}

    def find(self, ref: Any) -> str | None:
        """An asset id or a path -> the path inside the project, when the file is there."""
        from backlot.state import _resolve_asset_path

        if not isinstance(ref, str) or not ref.strip():
            return None
        if ref in self.by_id:
            return self.by_id[ref]
        try:
            found = _resolve_asset_path(self.dir, ref)
            return found.resolve().relative_to(self.root).as_posix() if found else None
        except (OSError, ValueError):
            return None

    def length(self, path: str) -> float | None:
        return duration_of(self.dir / path)

    def clip(self, path: str, start: float, end: float) -> dict[str, Any]:
        return {"path": path, "start": round(start, 3), "end": round(end, 3), "v": _version(self.dir / path)}


def _captions(files: _Files, state: dict[str, Any], length: float | None) -> list[dict[str, Any]]:
    edit = _dict(state["artifacts"].get("edit_decisions"))
    paths = [files.find(_dict(edit.get("subtitles")).get("source"))]
    paths += [a["path"] for a in files.assets if a["exists"] and Path(a["path"]).suffix.lower() in CAPTION_EXT]
    for folder in CAPTION_DIRS:
        base = files.dir / folder
        if base.is_dir():
            paths += [p.relative_to(files.dir).as_posix() for p in sorted(base.iterdir())
                      if p.is_file() and p.suffix.lower() in CAPTION_EXT]
    out = []
    for path in dict.fromkeys(p for p in paths if p and Path(p).suffix.lower() in CAPTION_EXT):
        try:
            file = files.dir / path
            if file.stat().st_size > MAX_CAPTION_BYTES:
                continue
            items = parse_captions(file.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
        # captions running past the end belong to another cut
        if items and (length is None or items[-1]["end"] <= length + 1):
            out.append({"path": path, "name": Path(path).name, "items": items})
    if out:
        return out
    script = _dict(state["artifacts"].get("script"))
    items = []
    for s in map(_dict, _list(script.get("sections"))):
        a, b, said = _num(s.get("start_seconds")), _num(s.get("end_seconds")), _text(s.get("text"))
        if a is not None and b is not None and b > a and said:
            items.append({"start": a, "end": b, "text": re.sub(r"\s+", " ", said)})
    if items and (length is None or _near(max(c["end"] for c in items), length)):
        return [{"path": None, "name": "From the script", "items": sorted(items, key=lambda c: c["start"])}]
    return []


def _voice(files: _Files, state: dict[str, Any], captions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The narration clips where the edit puts them; empty when nothing says where they play."""
    edit = _dict(state["artifacts"].get("edit_decisions"))
    clips: list[tuple[str, float, float | None]] = []
    for s in map(_dict, _list(_dict(_dict(edit.get("audio")).get("narration")).get("segments"))):
        path, start = files.find(s.get("asset_id")), _num(s.get("start_seconds"))
        if path and start is not None:
            clips.append((path, start, _num(s.get("end_seconds"))))
    spoken = [a["path"] for a in files.assets
              if a["exists"] and a["type"] == "narration" and Path(a["path"]).suffix.lower() in AUDIO_EXT]
    if not clips and spoken:
        try:  # Lemo-Opuscar films often keep the voice starts here: {"vo": {"L1": 0.6}}
            raw = json.loads((files.dir / "opuscar" / "timeline.json").read_text(encoding="utf-8"))
            starts = _dict(_dict(raw).get("vo"))
        except (OSError, ValueError):
            starts = {}
        placed = [(p, _num(starts.get(Path(p).stem))) for p in spoken]
        if all(start is not None for _, start in placed):
            clips = [(p, start, None) for p, start in placed if start is not None]
    if not clips and spoken:
        for track in captions:  # one caption per voice clip, each long enough for its clip: they start together
            lengths = [files.length(p) for p in spoken]
            if len(track["items"]) == len(spoken) and all(
                    d is not None and -0.3 <= (c["end"] - c["start"]) - d <= 2 for c, d in zip(track["items"], lengths)):
                clips = [(p, c["start"], None) for p, c in zip(spoken, track["items"])]
                break
    out = []
    for path, start, end in clips:
        real = files.length(path)
        stop = min((x for x in (end, start + real if real else None) if x is not None and x > start), default=None)
        if stop is not None:
            out.append(files.clip(path, start, stop))
    return sorted(out, key=lambda c: c["start"])


def _full_length(files: _Files, state: dict[str, Any], length: float | None, kind: str, video: str | None) -> list[dict[str, Any]]:
    """One sound file that runs through the whole video from its start (a voice or music track)."""
    try:
        from desktop.sound import in_film
    except ImportError:  # no numpy: believe the project's files
        video = None
    edit = _dict(state["artifacts"].get("edit_decisions"))
    refs = []
    if kind == "music":
        refs = [_dict(_dict(edit.get("audio")).get("music")).get("asset_id"), _dict(edit.get("music")).get("asset_id")]
    paths = [files.find(r) for r in refs]
    for folder in ("opuscar/stems", "assets/stems", "stems"):
        paths += [f"{folder}/{stem}.wav" for stem, k in STEMS.items()
                  if k == kind and (files.dir / folder / f"{stem}.wav").is_file()]
    if kind == "music":
        paths += [a["path"] for a in files.assets if a["exists"] and a["type"] == "music"]
    for path in dict.fromkeys(p for p in paths if p and Path(p).suffix.lower() in AUDIO_EXT):
        real = files.length(path)
        if real and length and real >= 0.9 * length and (video is None or in_film(files.dir / video, files.dir / path)):
            return [files.clip(path, 0.0, min(real, length))]
    return []


def _said(captions: list[dict[str, Any]], scene: dict[str, Any]) -> str | None:
    """What the first caption track says during a scene."""
    items = captions[0]["items"] if captions else []
    return " ".join(c["text"] for c in items if scene["start"] <= (c["start"] + c["end"]) / 2 < scene["end"]) or None


# ---------------------------------------------------------------- the timeline
def build(project_dir: Path, render: str | None = None) -> dict[str, Any]:
    """The whole timeline. ``render`` is one of the project's videos; default: the newest with sound."""
    from backlot.state import load_board_state

    project_dir = Path(project_dir)
    state = load_board_state(project_dir)
    renders = [r["path"] for r in state["media"]["renders"]]
    chosen = render if render in renders else None
    if chosen is None:  # "<name>.picture.mp4" is the silent picture an engine keeps next to the film
        chosen = next((r for r in renders if not Path(r).stem.endswith(".picture")), renders[0] if renders else None)
    length = duration_of(project_dir / chosen) if chosen else None
    scenes = _scenes(state, length)
    end = length or max((s["end"] for s in scenes["scenes"]), default=None)
    files = _Files(project_dir, state)
    captions = _captions(files, state, end)
    in_time = scenes["matches"] or not chosen  # scenes and captions share one clock
    for scene in scenes["scenes"]:
        scene["words"] = (_said(captions, scene) if in_time else None) or scene["narration"]
    return {
        "title": state["title"],
        "render": {"path": chosen, "duration": length, "v": _version(project_dir / chosen)} if chosen else None,
        "renders": renders,
        # the plan may run longer than the video: the timeline shows all of it
        "duration": max([x for x in (length, *(s["end"] for s in scenes["scenes"])) if x], default=0),
        **scenes,
        "captions": captions,
        "voice": _full_length(files, state, end, "voice", chosen) or _voice(files, state, captions),
        "music": _full_length(files, state, end, "music", chosen),
    }


# ---------------------------------------------------------------- exports
def captions_srt(timeline: dict[str, Any], path: str | None = None) -> str | None:
    tracks = timeline["captions"]
    track = next((t for t in tracks if t["path"] == path), None) if path else (tracks[0] if tracks else None)
    return to_srt(track["items"]) if track else None


def script_md(timeline: dict[str, Any]) -> str | None:
    """The scenes with their times, pictures and words, as a page to read or send."""
    if not timeline["scenes"]:
        return None

    def clock(t: float) -> str:
        return f"{int(t // 60)}:{t % 60:04.1f}"

    out = [f"# {timeline['title']}", ""]
    if timeline["render"] and not timeline["matches"]:
        out += ["*Scene times are from the plan; the finished video's are different.*", ""]
    for i, s in enumerate(timeline["scenes"], 1):
        out += [f"## {i}. {s['title']} ({clock(s['start'])} – {clock(s['end'])})", ""]
        if s["description"] and s["description"] != s["title"]:
            out += [s["description"], ""]
        shot = " · ".join(x for x in (s["framing"], s["movement"]) if x)
        if shot:
            out += [f"*Shot:* {shot}", ""]
        if s["words"]:
            out += ["> " + re.sub(r"\s*\n\s*", "\n> ", s["words"]), ""]
    return "\n".join(out)

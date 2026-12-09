"""Change how loud the voice, the music and the rest are in a finished video, without the agent.

A production rarely keeps every sound it mixed, so the mix is not made again. Instead the sounds that
are there (voice clips, a music track) are looked up in the finished sound: where they start to the
sample, and how loud they are at every moment, which also catches fades, ducking and limiting. What
they explain becomes a layer of its own, and the film minus those layers is "everything else". All
layers at their old level add up to exactly the old sound, so nothing is lost that was never kept.

    open_layers()  the layers of one video as one multichannel file, for the page to play and mix live
    save()         a new video next to the old one: the same picture, the sound with the new levels

The layers are separated well, not perfectly, so a level can be changed by MIN_DB to MAX_DB, not muted.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import wave
from contextlib import suppress
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

VERSION = 1             # of the separation: another one makes the layers again
RATE = 48_000
LOW = 8_000             # enough to find a sound, and quick
HOP = RATE // 200       # gains are measured every 5 ms
WINDOW_S = {"voice": 0.1, "music": 0.6}  # how fast a layer's level may change
FOUND = 20.0            # how far a match stands out: sounds in a film score 80 and more, others about 4
MAX_SECONDS = 600       # everything is in memory while it is taken apart
MIN_DB, MAX_DB = -12, 6
SCALE = 0.5             # room above full scale in the layers' file
KEEP_FILES = 3          # layer files kept on this PC, all projects together
AUDIBLE = 1e-3          # a layer with less of the film's loudness than this has nothing to turn up
LAYERS = ("voice", "music", "other")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
_one = threading.Lock()


class SoundError(RuntimeError):
    """Why it did not work, in words for the person."""


# ---------------------------------------------------------------- reading sounds
def _key(path: Path) -> tuple[str, int, int]:
    st = path.stat()
    return str(path), st.st_mtime_ns, st.st_size


def _decode(path: Path | str, rate: int, channels: int) -> np.ndarray:
    """(samples, channels); empty when the file has no sound."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SoundError("ffmpeg is missing. Open Setup to install it.")
    # first_pts: a sound that starts a little after the picture keeps its place
    raw = subprocess.run([ffmpeg, "-v", "quiet", "-nostdin", "-i", str(path), "-vn", "-t", str(MAX_SECONDS + 1),
                          "-af", "aresample=async=1:first_pts=0", "-ac", str(channels), "-ar", str(rate), "-f", "f32le", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW).stdout
    data = np.frombuffer(raw[: len(raw) // (4 * channels) * 4 * channels], np.float32)
    return np.nan_to_num(data, posinf=0, neginf=0).reshape(-1, channels)


@lru_cache(maxsize=4)
def _low(path: str, _mtime: int, _size: int) -> np.ndarray:
    return _decode(path, LOW, 1)[:, 0]


# ---------------------------------------------------------------- finding a sound in the film
def _find(film: np.ndarray, sound: np.ndarray, start: int, width: int, rate: int) -> tuple[int, float]:
    """Where ``sound`` begins in ``film`` (mono, near sample ``start``), and how clearly (see FOUND)."""
    low = max(0, start - width)
    part = film[low: start + len(sound) + width]
    room = start + width - low + 1  # the places it may begin at
    if len(part) < rate // 10 or not np.any(sound) or not np.any(part):
        return start, 0.0
    n = 1 << int(np.ceil(np.log2(len(part) + len(sound))))
    cross = np.fft.rfft(part, n) * np.conj(np.fft.rfft(sound, n))
    hz = np.fft.rfftfreq(n, 1 / rate)
    cross[(hz < 80) | (hz > min(8000, rate * 0.45))] = 0
    cross /= np.abs(cross) + 1e-12  # only the timing counts, not which pitches are loud
    match = np.abs(np.fft.irfft(cross, n)[:room])
    at = int(np.argmax(match))
    near = rate // 200
    rest = np.concatenate([match[: max(0, at - near)], match[at + near:]])
    return low + at, float(match[at] / (np.sqrt(np.mean(rest ** 2)) + 1e-12)) if len(rest) > near else 0.0


def in_film(film: Path, sound: Path) -> bool:
    """Is this sound file really what plays from the start of the film? (Projects keep tracks they did not use.)"""
    try:
        return _in_film(_key(film), _key(sound))
    except (OSError, SoundError):
        return False


@lru_cache(maxsize=256)
def _in_film(film: tuple[str, int, int], sound: tuple[str, int, int]) -> bool:
    heard = _low(*film)[: 240 * LOW]  # four minutes tell
    return _find(heard, _low(*sound)[: len(heard)], 0, LOW // 2, LOW)[1] >= FOUND


def _placed(film: np.ndarray, film_low: np.ndarray, path: Path, start: float, length: float) -> tuple[int, np.ndarray] | None:
    """A sound file with the sample it starts at, or None when the film does not have it there."""
    sound = _decode(path, RATE, 2)[: int(length * RATE) + RATE // 2]
    small = _decode(path, LOW, 1)[: int(length * LOW) + LOW // 2, 0]
    if not len(sound):
        return None
    at, score = _find(film_low, small[: len(film_low)], int(start * LOW), int(0.6 * LOW), LOW)
    if score < FOUND:
        return None
    # to the sample, by its loudest ten seconds
    piece = min(len(sound), 10 * RATE)
    power = np.concatenate([[0.0], np.cumsum(np.sum(sound.astype(np.float64) ** 2, 1))])
    begin = int(np.argmax(power[piece:] - power[:-piece]))
    guess = at * (RATE // LOW) + begin
    if guess >= len(film):
        return None
    exact, _ = _find(film.sum(1), sound[begin: begin + piece].sum(1), guess, RATE // 100, RATE)
    return exact - begin, sound


# ---------------------------------------------------------------- taking the film apart
def _smooth(x: np.ndarray, width: int) -> np.ndarray:
    """A centred moving average over time, twice (so it has no corners)."""
    n = len(x)
    i = np.arange(n)
    low, high = np.clip(i - width // 2, 0, n), np.clip(i + width // 2 + 1, 0, n)
    for _ in range(2):
        total = np.concatenate([np.zeros((1, *x.shape[1:])), np.cumsum(x, 0)])
        x = (total[high] - total[low]) / (high - low).reshape((-1,) + (1,) * (x.ndim - 1))
    return x


def _blocks(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    n = len(a) // HOP * HOP
    return np.sum(a[:n] * b[:n], 1, dtype=np.float64).reshape(-1, HOP).sum(1)


def _levels(film: np.ndarray, sounds: list[np.ndarray], window_s: float) -> np.ndarray:
    """How loud each sound is in the film over time (blocks, sounds): least squares in sliding windows."""
    k = len(sounds)
    own = np.zeros((len(film) // HOP, k, k))
    hit = np.zeros((len(film) // HOP, k))
    for i in range(k):
        hit[:, i] = _blocks(film, sounds[i])
        for j in range(i, k):
            own[:, i, j] = own[:, j, i] = _blocks(sounds[i], sounds[j])
    whole = np.linalg.lstsq(own.sum(0), hit.sum(0), rcond=None)[0].clip(0)  # for the whole film: what quiet moments fall back to
    pull = 1e-3 * np.trace(own, axis1=1, axis2=2).mean() + 1e-12
    width = max(1, round(window_s * RATE / HOP))
    left = _smooth(own, width) + pull * np.eye(k)
    right = _smooth(hit, width) + pull * whole
    return np.clip(np.linalg.solve(left, right[:, :, None])[:, :, 0], 0, 3 * whole + 1e-9)


def _at_level(sound: np.ndarray, level: np.ndarray) -> np.ndarray:
    n = len(sound)
    gain = np.interp(np.arange(n) / HOP - 0.5, np.arange(len(level)), level).astype(np.float32)
    return sound * gain[:, None]


def separate(film: np.ndarray, sounds: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """The film's sound as layers that add up to it: each known sound as loud as it is in there, and the rest."""
    names = list(sounds)
    first = _levels(film, [sounds[n] for n in names], max(WINDOW_S[n] for n in names))
    parts = {n: _at_level(sounds[n], first[:, i]) for i, n in enumerate(names)}
    for _ in range(2):  # then each at its own speed, against what the others leave
        for n in names:
            left = film.copy()
            for other in names:
                if other != n:
                    left -= parts[other]
            parts[n] = _at_level(sounds[n], _levels(left, [sounds[n]], WINDOW_S[n])[:, 0])
    rest = film.copy()
    for part in parts.values():
        rest -= part
    return {**parts, "other": rest}


# ---------------------------------------------------------------- loudness
def _weights(n: int) -> np.ndarray:
    """How much each pitch counts for loudness (ITU-R BS.1770), as power."""
    z = np.exp(-2j * np.pi * np.arange(n // 2 + 1) / n)
    shelf = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z ** 2) / (1 - 1.69065929318241 * z + 0.73248077421585 * z ** 2)
    high = (1 - 2 * z + z ** 2) / (1 - 1.99004745483398 * z + 0.99007225036621 * z ** 2)
    return np.abs(shelf * high) ** 2


def loudness(layers: list[np.ndarray]) -> list[list[float]]:
    """What the layers and their overlap add to the film's loudness; the whole table adds up to 1."""
    size, k = 8192, len(layers)
    count = len(layers[0]) // size
    if not count:
        return (np.eye(k) / k).tolist()
    weight = _weights(size)
    table = np.zeros((count, k, k))
    for c in range(count):
        spec = np.stack([np.fft.rfft(x[c * size: (c + 1) * size], axis=0) for x in layers])  # layer, pitch, channel
        table[c] = np.einsum("ipc,jpc,p->ij", spec, spec.conj(), weight).real
    power = table.sum((1, 2))
    loud = power > max(power.mean() * 0.1, 1e-12)  # pauses don't count
    total = table[loud].sum(0) if loud.any() else np.eye(k)
    return (total / total.sum()).tolist()


def gains(table: list[list[float]], levels_db: list[float]) -> list[float]:
    """The layers' factors. Louder layers make the others quieter instead of the film louder than it was."""
    g = 10 ** (np.array(levels_db, float) / 20)
    power = float(g @ np.array(table) @ g)
    return (g * min(1.0, power ** -0.5 if power > 0 else 1.0)).tolist()


# ---------------------------------------------------------------- the layers of one video
def open_layers(project_dir: Path, cache: Path, data: dict[str, Any]) -> dict[str, Any]:
    """The layers of the timeline's video (``data`` from desktop/timeline.py), made once and kept in ``cache``.

    {"key", "layers": [names], "audible": [names], "table"}; fewer than two audible layers: nothing to balance."""
    render = data["render"]
    if not render:
        raise SoundError("There is no video yet.")
    if (render["duration"] or 0) > MAX_SECONDS:
        raise SoundError(f"This works for videos up to {MAX_SECONDS // 60} minutes. Ask the agent in the Studio tab for this one.")
    known = {name: data[name] for name in ("voice", "music") if data[name]}
    film_path = project_dir / render["path"]
    try:
        made_from = [VERSION, _key(film_path)[1:], render["path"],
                     {n: [[c["path"], c["start"], c["end"], *_key(project_dir / c["path"])[1:]] for c in clips] for n, clips in known.items()}]
    except OSError as exc:
        raise SoundError("A sound file is missing. Look at the project again.") from exc
    key = hashlib.sha1(json.dumps(made_from, sort_keys=True).encode()).hexdigest()[:20]
    with _one:
        info = _cached(cache, key)
        if info is None:
            try:
                info = {"key": key, **_make(project_dir, film_path, known, cache, key)}
                (cache / f"{key}.json").write_text(json.dumps(info), encoding="utf-8")
            except MemoryError as exc:
                raise SoundError("There is not enough free memory on this PC. Close other programs and try again.") from exc
            except OSError as exc:
                raise SoundError(f"The sound could not be opened: {exc}") from exc
        return info


def layer_file(cache: Path, key: str) -> Path | None:
    path = cache / f"{key}.wav"
    return path if key.isalnum() and path.is_file() else None


def _cached(cache: Path, key: str) -> dict[str, Any] | None:
    try:
        info = json.loads((cache / f"{key}.json").read_text(encoding="utf-8"))
        if info["layers"] and not layer_file(cache, key):
            return None
        return info
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _make(project_dir: Path, film_path: Path, known: dict[str, list[dict[str, Any]]], cache: Path, key: str) -> dict[str, Any]:
    cache.mkdir(parents=True, exist_ok=True)
    nothing = {"layers": [], "audible": [], "table": []}
    film = _decode(film_path, RATE, 2) if known else np.zeros((0, 2), np.float32)
    if len(film) < RATE:
        return nothing
    film_low = _low(*_key(film_path))
    sounds = {}
    for name, clips in known.items():
        track = np.zeros_like(film)
        wanted = found = 0.0
        for clip in clips:
            wanted += clip["end"] - clip["start"]
            place = _placed(film, film_low, project_dir / clip["path"], clip["start"], clip["end"] - clip["start"])
            if place is None:
                continue
            found += clip["end"] - clip["start"]
            at, sound = place
            sound = sound[max(0, -at): max(0, len(film) - at)]
            track[max(0, at): max(0, at) + len(sound)] += sound
        if found >= 0.9 * wanted:  # half a voice at another level would be worse than none
            sounds[name] = track
    if not sounds:
        return nothing
    parts = separate(film, sounds)
    names = [n for n in LAYERS if n in parts]
    table = loudness([parts[n] for n in names])
    tmp = cache / f"{key}.part"
    try:
        with wave.open(str(tmp), "wb") as out:
            out.setnchannels(2 * len(names))
            out.setsampwidth(2)
            out.setframerate(RATE)
            for at in range(0, len(film), 10 * RATE):
                block = np.concatenate([parts[n][at: at + 10 * RATE] for n in names], 1)
                out.writeframes((np.clip(block * SCALE, -1, 1) * 32767).round().astype("<i2").tobytes())
        os.replace(tmp, cache / f"{key}.wav")
    finally:
        tmp.unlink(missing_ok=True)
    _prune(cache)
    return {"layers": names, "audible": [n for i, n in enumerate(names) if table[i][i] >= AUDIBLE], "table": table}


def _prune(cache: Path) -> None:
    """The newest few layer files stay; they are big and quick to make again. (sessions/<project>/sound/ of every project)"""
    files = sorted(cache.parent.parent.glob(f"*/{cache.name}/*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[KEEP_FILES:]:
        with suppress(OSError):  # one may be playing
            old.unlink()
            old.with_suffix(".json").unlink(missing_ok=True)


# ---------------------------------------------------------------- a new video with the new levels
def _note_path(video: Path) -> Path:
    return video.with_name(video.name + ".sound.json")


def origin(project_dir: Path, render: str, renders: list[str]) -> tuple[str, dict[str, float]]:
    """The video to start from and the levels it has now. One made here starts from its original again."""
    try:
        note = json.loads(_note_path(project_dir / render).read_text(encoding="utf-8"))
        source = note["from"]
        if source in renders and (project_dir / source).stat().st_mtime_ns == note["from_version"]:
            return source, _check(note["levels"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, SoundError):
        pass
    return render, {}


def _check(levels: Any) -> dict[str, float]:
    if not isinstance(levels, dict) or not set(levels) <= set(LAYERS):
        raise SoundError("unknown sound")
    for value in levels.values():
        if type(value) not in (int, float) or not MIN_DB <= value <= MAX_DB:
            raise SoundError(f"a level is {MIN_DB} to +{MAX_DB}")
    return {name: float(value) for name, value in levels.items() if value}


def for_agent(project_dir: Path, render: str | None, renders: list[str]) -> str:
    """What the agent has to know about a video made here, so its next one keeps the levels."""
    source, levels = origin(project_dir, render, renders) if render else ("", {})
    return _told(render or "", source, levels) if levels else ""


def _told(video: str, source: str, levels: dict[str, float]) -> str:
    said = ", ".join(f"{'everything else' if n == 'other' else n} {levels[n]:+g} dB" for n in LAYERS if levels.get(n))
    return (f"{video} is {source} with volumes the person set in the Timeline tab: {said}. The picture is the same. "
            f"Keep this balance when you mix the sound of a new version.")


def save(project_dir: Path, cache: Path, render: str, info: dict[str, Any], levels: Any) -> str:
    """Write the video again with these levels, under a new name. The picture is copied, not encoded again."""
    with _one:  # one name for one video, and the layers stay until it is written
        return _save(project_dir, cache, render, info, _check(levels))


def _save(project_dir: Path, cache: Path, render: str, info: dict[str, Any], wanted: dict[str, float]) -> str:
    if not wanted:
        raise SoundError("Move a slider first.")
    layers = layer_file(cache, info["key"])
    if layers is None or not set(wanted) <= set(info["audible"]):
        raise SoundError("The sound has to be opened again.")
    factors = [g / SCALE for g in gains(info["table"], [wanted.get(n, 0.0) for n in info["layers"]])]
    side = ["+".join(f"{g:.5f}*c{2 * i + c}" for i, g in enumerate(factors)) for c in (0, 1)]
    source = project_dir / render
    webm = source.suffix.lower() == ".webm"
    n = 1
    while (target := source.with_name(f"{source.stem}_sound{n if n > 1 else ''}{source.suffix}")).exists():
        n += 1
    part = target.with_name(f".{target.stem}.{time.time_ns()}.part")  # not a video to the app until it is whole
    # the limiter looks between the samples too (192 kHz) and leaves room for what the encoding adds
    mix = (f"[1:a]aformat=sample_fmts=fltp,pan=stereo|c0={side[0]}|c1={side[1]},aresample=192000,"
           "alimiter=limit=0.84:attack=10:release=200:level=disabled:latency=1,aresample=48000[a]")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SoundError("ffmpeg is missing. Open Setup to install it.")
    try:
        done = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-nostdin", "-i", str(source), "-i", str(layers), "-filter_complex", mix,
             "-map", "0:v", "-map", "[a]", "-map", "0:s?", "-c", "copy", "-c:a", "libopus" if webm else "aac", "-b:a", "256k",
             *([] if webm else ["-movflags", "+faststart"]),
             "-f", {".webm": "webm", ".mov": "mov", ".mkv": "matroska"}.get(source.suffix.lower(), "mp4"), str(part)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
        if done.returncode or not part.is_file() or not part.stat().st_size:
            raise SoundError(f"The video could not be written: {(done.stderr.strip().splitlines() or ['no reason given'])[-1][:300]}")
        name = target.relative_to(project_dir).as_posix()
        _note_path(target).write_text(json.dumps(
            {"from": render, "from_version": source.stat().st_mtime_ns, "levels": wanted, "note": _told(name, render, wanted)},
            indent=1), encoding="utf-8")
        os.replace(part, target)
    except OSError as exc:
        raise SoundError(f"The video could not be written: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)
    return name

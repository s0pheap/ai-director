"""Khmer narration from the team's own VoxCPM2 server, with word timings from its aligner.

The two servers run on the team's lab network (no key, no cost). Their addresses come from the
settings, never from this file:

    VOXCPM_TTS_URL     narration server   GET /health, POST /tts, POST /tts/clone
    VOXCPM_ALIGN_URL   aligner            POST /align
    VOXCPM_ALIGN_TAU   aligner threshold  (same value as the lab app's TAU)

/tts answers a 48 kHz mono WAV (X-Audio-Duration header: its length). /tts/clone is a form with
text, model, seed, denoise and reference_audio (a 6-9 s clip). /align takes a form with audio, text,
tau and normalize and answers {avg_score, passed, words: [{start, end, ...}]}.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import time
import wave
from pathlib import Path
from typing import Any

from tools.base_tool import (
    BaseTool,
    Determinism,
    ExecutionMode,
    ResourceProfile,
    RetryPolicy,
    ToolResult,
    ToolRuntime,
    ToolStability,
    ToolStatus,
    ToolTier,
)

ENV_TTS = "VOXCPM_TTS_URL"
ENV_ALIGN = "VOXCPM_ALIGN_URL"
ENV_TAU = "VOXCPM_ALIGN_TAU"
DEFAULT_MODEL = "base"
DEFAULT_SEED = 1
MAX_CHARS = 400          # one /tts request; longer text is split on sentence ends and joined
CLONE_CLIP_S = (6.0, 9.0)
INSTALL = (
    "Set VOXCPM_TTS_URL (and VOXCPM_ALIGN_URL for word timings) to the lab servers, e.g. in the desktop "
    "app's Settings > Lab voice. The PC must be on the lab network."
)

_SENTENCE = re.compile(r"(?<=[។៕.!?])\s*|\n{2,}")


def _url(env: str) -> str | None:
    value = (os.environ.get(env) or "").strip().rstrip("/")
    return value if value.startswith(("http://", "https://")) else None


def tau() -> float | None:
    try:
        return float(os.environ[ENV_TAU])
    except (KeyError, ValueError):
        return None


def split_text(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Sentence-sized chunks (Khmer ។ ៕ and . ! ?), each at most `limit` characters."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    chunks: list[str] = []
    current = ""
    for piece in (p.strip() for p in _SENTENCE.split(text)):
        if not piece:
            continue
        while len(piece) > limit:  # one overlong sentence: cut at a space, else hard
            cut = piece.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            if current:
                chunks.append(current)
                current = ""
            chunks.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        joined = f"{current} {piece}".strip() if current else piece
        if len(joined) <= limit:
            current = joined
        else:
            chunks.append(current)
            current = piece
    if current:
        chunks.append(current)
    return chunks


def join_wavs(parts: list[bytes], path: Path) -> float:
    """Write the WAV takes one after another into `path`; returns the length in seconds."""
    path.parent.mkdir(parents=True, exist_ok=True)
    params = None
    frames = 0
    with wave.open(str(path), "wb") as out:
        for data in parts:
            with wave.open(io.BytesIO(data), "rb") as take:
                p = (take.getnchannels(), take.getsampwidth(), take.getframerate())
                if params is None:
                    params = p
                    out.setnchannels(p[0])
                    out.setsampwidth(p[1])
                    out.setframerate(p[2])
                elif p != params:
                    raise ValueError(f"takes differ in format: {p} vs {params}")
                chunk = take.readframes(take.getnframes())
                out.writeframes(chunk)
                frames += take.getnframes()
    return frames / params[2] if params else 0.0


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data), "rb") as take:
        return take.getnframes() / take.getframerate()


class VoxCPMTTS(BaseTool):
    name = "voxcpm_tts"
    version = "0.1.0"
    tier = ToolTier.VOICE
    capability = "tts"
    provider = "voxcpm"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC  # repeatable with the same seed
    runtime = ToolRuntime.LOCAL  # the team's own servers on the lab network: free

    dependencies = [f"env:{ENV_TTS}"]
    install_instructions = INSTALL
    agent_skills = ["text-to-speech"]

    capabilities = ["text_to_speech", "voice_cloning", "word_timestamps"]
    supports = {
        "voice_cloning": True,
        "word_timestamps": True,
        "long_text_chunking": True,
        "multilingual": True,
        "khmer": True,
    }
    best_for = [
        "Khmer narration (the team's VoxCPM2 model)",
        "a cloned voice from a 6-9 second reference clip",
        "word timings for Khmer captions and cuts (aligner)",
        "free, repeatable takes (same seed, same take)",
    ]
    not_good_for = ["use outside the lab network", "multi-speaker dialogue in one request"]

    input_schema = {
        "type": "object",
        "properties": {
            "operation": {"type": "string", "enum": ["generate", "clone", "align", "health"], "default": "generate",
                          "description": "generate: speak text. clone: speak text in the voice of reference_audio. "
                                         "align: word timings for an existing audio file. health: is the server up."},
            "text": {"type": "string", "description": "Text to speak (or, for align, the text that was spoken)."},
            "model": {"type": "string", "default": DEFAULT_MODEL, "description": "Server model name."},
            "seed": {"type": "integer", "default": DEFAULT_SEED, "description": "Same seed + text = same take."},
            "normalize": {"type": "boolean", "default": True, "description": "Normalize numbers and symbols in the text."},
            "reference_audio": {"type": "string", "description": "clone: path to a clean 6-9 s clip of the voice."},
            "denoise": {"type": "boolean", "default": True, "description": "clone: clean the reference clip first."},
            "audio_path": {"type": "string", "description": "align: the .wav to time."},
            "align": {"type": "boolean", "default": False,
                      "description": "generate/clone: also return word timings (needs VOXCPM_ALIGN_URL)."},
            "output_path": {"type": "string", "description": ".wav (native, 48 kHz mono) or .mp3 (ffmpeg)."},
        },
    }

    resource_profile = ResourceProfile(cpu_cores=1, ram_mb=256, vram_mb=0, disk_mb=100, network_required=True)
    retry_policy = RetryPolicy(max_retries=1, retryable_errors=["timeout", "connection"])
    idempotency_key_fields = ["operation", "text", "model", "seed", "normalize", "reference_audio", "denoise"]
    side_effects = ["writes an audio file to output_path", "calls the team's lab voice server"]
    user_visible_verification = ["Listen for mispronounced words; check align 'passed' and avg_score"]

    _health: tuple[float, bool] | None = None

    # ------------------------------------------------------------------ status
    def _reachable(self) -> bool:
        base = _url(ENV_TTS)
        if not base:
            return False
        now = time.time()
        cached = VoxCPMTTS._health
        if cached and now - cached[0] < 60:
            return cached[1]
        try:
            import requests

            ok = requests.get(f"{base}/health", timeout=2).ok
        except Exception:  # noqa: BLE001 - off the lab network, server down
            ok = False
        VoxCPMTTS._health = (now, ok)
        return ok

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if self._reachable() else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    def estimate_runtime(self, inputs: dict[str, Any]) -> float:
        return 5.0 + len(inputs.get("text") or "") / 20.0

    # ------------------------------------------------------------------ calls
    @staticmethod
    def _post(url: str, **kwargs: Any):
        import requests

        r = requests.post(url, timeout=kwargs.pop("timeout", 300), **kwargs)
        if not r.ok:
            raise RuntimeError(f"{url.rsplit('/', 1)[-1]} answered {r.status_code}: {r.text[:300]}")
        return r

    def _speak(self, text: str, inputs: dict[str, Any], clip: Path | None) -> bytes:
        base = _url(ENV_TTS)
        model = str(inputs.get("model") or DEFAULT_MODEL)
        seed = int(inputs.get("seed", DEFAULT_SEED))
        if clip is None:
            body = {"text": text, "model": model, "seed": seed, "normalize": bool(inputs.get("normalize", True))}
            return self._post(f"{base}/tts", json=body).content
        with clip.open("rb") as fh:
            form = {"text": text, "model": model, "seed": str(seed),
                    "denoise": "true" if inputs.get("denoise", True) else "false"}
            return self._post(f"{base}/tts/clone", data=form,
                              files={"reference_audio": (clip.name, fh, "audio/wav")}).content

    def _align(self, audio: bytes, text: str, normalize: bool = True) -> dict[str, Any]:
        base = _url(ENV_ALIGN)
        if not base:
            raise RuntimeError(f"{ENV_ALIGN} is not set: word timings need the aligner")
        value = tau()
        if value is None:
            raise RuntimeError(f"{ENV_TAU} is not set: use the same value as the lab app's TAU")
        form = {"text": text, "tau": str(value), "normalize": "true" if normalize else "false"}
        return self._post(f"{base}/align", data=form, files={"audio": ("take.wav", audio, "audio/wav")}).json()

    # ------------------------------------------------------------------ main
    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        op = inputs.get("operation") or "generate"
        start = time.time()
        if op == "health":
            VoxCPMTTS._health = None
            return ToolResult(success=True, data={"tts": self._reachable(), "tts_url_set": bool(_url(ENV_TTS)),
                                                  "align_url_set": bool(_url(ENV_ALIGN)), "tau_set": tau() is not None})
        if op == "align":
            return self._run_align(inputs, start)
        if op not in ("generate", "clone"):
            return ToolResult(success=False, error=f"unknown operation {op!r}")
        if not _url(ENV_TTS):
            return ToolResult(success=False, error=f"{ENV_TTS} is not set. {INSTALL}")

        text = str(inputs.get("text") or "").strip()
        if not text:
            return ToolResult(success=False, error="text is required")
        clip = None
        if op == "clone":
            clip = Path(str(inputs.get("reference_audio") or ""))
            if not clip.is_file():
                return ToolResult(success=False, error="clone needs reference_audio: a 6-9 s .wav clip of the voice")

        output = Path(inputs.get("output_path") or "voxcpm_tts.wav")
        suffix = output.suffix.lower() or ".wav"
        if suffix not in (".wav", ".mp3"):
            return ToolResult(success=False, error="output_path must end in .wav or .mp3")

        chunks = split_text(text)
        takes: list[bytes] = []
        words: list[dict[str, Any]] = []
        scores: list[float] = []
        passed = True
        offset = 0.0
        try:
            for chunk in chunks:
                audio = self._speak(chunk, inputs, clip)
                if not audio:
                    raise RuntimeError("the server returned no audio")
                takes.append(audio)
                if inputs.get("align"):
                    timing = self._align(audio, chunk, bool(inputs.get("normalize", True)))
                    for w in timing.get("words") or []:
                        w = dict(w)
                        for k in ("start", "end"):
                            if isinstance(w.get(k), (int, float)):
                                w[k] = round(w[k] + offset, 3)
                        words.append(w)
                    if isinstance(timing.get("avg_score"), (int, float)):
                        scores.append(float(timing["avg_score"]))
                    passed = passed and bool(timing.get("passed", True))
                offset += wav_seconds(audio)
            wav_path = output if suffix == ".wav" else output.with_suffix(".wav")
            duration = join_wavs(takes, wav_path)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"VoxCPM failed: {exc}")

        final = wav_path
        if suffix == ".mp3":
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                return ToolResult(success=False, artifacts=[str(wav_path)], error="ffmpeg is needed for .mp3; the .wav was kept")
            proc = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(wav_path), "-q:a", "2", str(output)],
                                  capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                return ToolResult(success=False, artifacts=[str(wav_path)], error=f"ffmpeg failed: {proc.stderr[-500:]}")
            wav_path.unlink(missing_ok=True)
            final = output

        data: dict[str, Any] = {
            "provider": "voxcpm", "operation": op, "model": str(inputs.get("model") or DEFAULT_MODEL),
            "seed": int(inputs.get("seed", DEFAULT_SEED)), "output": str(final), "format": suffix.lstrip("."),
            "duration_seconds": round(duration, 3), "chunks": len(chunks),
        }
        if inputs.get("align"):
            data["alignment"] = {"words": words, "passed": passed,
                                 "avg_score": round(sum(scores) / len(scores), 4) if scores else None}
        return ToolResult(success=True, data=data, artifacts=[str(final)], cost_usd=0.0,
                          duration_seconds=round(time.time() - start, 2), model=data["model"])

    def _run_align(self, inputs: dict[str, Any], start: float) -> ToolResult:
        audio = Path(str(inputs.get("audio_path") or ""))
        text = str(inputs.get("text") or "").strip()
        if not audio.is_file() or not text:
            return ToolResult(success=False, error="align needs audio_path (an existing .wav) and text")
        try:
            timing = self._align(audio.read_bytes(), text, bool(inputs.get("normalize", True)))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"VoxCPM align failed: {exc}")
        return ToolResult(success=True, data={"provider": "voxcpm", "operation": "align", **timing},
                          cost_usd=0.0, duration_seconds=round(time.time() - start, 2))

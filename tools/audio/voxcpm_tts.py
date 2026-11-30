"""Khmer narration from the team's VoxCPM2 server (with fine-tuned voices), plus word timings from
the Khmer forced aligner.

Both servers run on the team's lab network and each has its own key. Everything comes from the
settings, never from this file:

    VOXCPM_TTS_URL         narration server, e.g. http://<host>:8808   GET /health, POST /tts, /tts/clone
    VOXCPM_TTS_API_KEY     its key (X-API-Key)
    VOXCPM_ALIGN_URL       aligner, e.g. http://<host>:8809             POST /align
    VOXCPM_ALIGN_API_KEY   its key (the TTS key does not work here)
    VOXCPM_ALIGN_TAU       optional pass mark for the aligner score (0-1)
    VOXCPM_VOICE           the default voice (model); empty: the team voice, sopheap
    VOXCPM_REFERENCE_AUDIO_PATH  a voice clip to clone; empty: the team clip AI Director Setup.exe installs
                           (<app data>/voice/reference.wav), if there is one. "none": no cloning.

/tts answers a 48 kHz mono 16-bit WAV (headers X-Audio-Duration, X-Model). The voices ("models": base and
the LoRAs such as opal) are listed by /health and change on the server, so they are read, not hard-coded.
The server splits long text into sentences itself (split_sentences); text over 5000 characters is sent in
parts here and the parts joined. /align answers per-word start/end, actual_start/actual_end (the sound
itself: use these for subtitles) and a score.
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
ENV_TTS_KEY = "VOXCPM_TTS_API_KEY"
ENV_ALIGN = "VOXCPM_ALIGN_URL"
ENV_ALIGN_KEY = "VOXCPM_ALIGN_API_KEY"
ENV_TAU = "VOXCPM_ALIGN_TAU"
ENV_VOICE = "VOXCPM_VOICE"
ENV_REFERENCE = "VOXCPM_REFERENCE_AUDIO_PATH"
MAX_CHARS = 5000          # one /tts request
MAX_ALIGN_CHARS = 20000   # one /align request
SPLIT_OVER = 200          # longer text: let the server speak it sentence by sentence
TTS_TIMEOUT = (5, 300)    # (connect, read) seconds: the server works one request at a time
ALIGN_TIMEOUT = (5, 120)
BACKOFF = (3, 10, 30)     # waits between tries when the server is restarting (it loads for ~3 minutes)
INSTALL = (
    "Set VOXCPM_TTS_URL and VOXCPM_TTS_API_KEY (and VOXCPM_ALIGN_URL + VOXCPM_ALIGN_API_KEY for word timings) "
    "in the desktop app's Settings > Lab voice. The PC must be on the lab network."
)

_SENTENCE = re.compile(r"(?<=[។៕.!?])\s*|\n{2,}")


class ServerError(RuntimeError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


def _url(env: str) -> str | None:
    value = (os.environ.get(env) or "").strip().rstrip("/")
    return value if value.startswith(("http://", "https://")) else None


def _headers(env_key: str) -> dict[str, str]:
    key = (os.environ.get(env_key) or "").strip()
    return {"X-API-Key": key} if key else {}


def tau() -> float | None:
    try:
        value = float(os.environ[ENV_TAU])
    except (KeyError, ValueError):
        return None
    return value if 0.0 <= value <= 1.0 else None


TEAM_VOICE = "sopheap"


def team_clip() -> Path:
    """Where the Setup puts the team's voice clip (the desktop app's data folder; the clip is not in the repo)."""
    home = os.environ.get("OPENMONTAGE_DESKTOP_HOME") or str(Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "OpenMontageDesktop")
    return Path(home) / "voice" / "reference.wav"


def default_voice() -> str | None:
    return (os.environ.get(ENV_VOICE) or "").strip() or TEAM_VOICE


def default_reference() -> Path | None:
    value = (os.environ.get(ENV_REFERENCE) or "").strip().strip('"')
    if value.lower() == "none":
        return None
    if value:
        return Path(value).expanduser()
    clip = team_clip()
    return clip if clip.is_file() else None


def split_text(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Parts of at most `limit` characters, cut at sentence ends (Khmer ។ ៕ and . ! ?)."""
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
                out.writeframes(take.readframes(take.getnframes()))
                frames += take.getnframes()
    return frames / params[2] if params else 0.0


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data), "rb") as take:
        return take.getnframes() / take.getframerate()


def _detail(response) -> str:
    try:
        detail = response.json().get("detail")
    except Exception:  # noqa: BLE001 - not JSON
        return (response.text or "")[:300]
    if isinstance(detail, list):  # 422: [{loc, msg, type}]
        return "; ".join(f"{'.'.join(str(x) for x in d.get('loc', [])[1:])}: {d.get('msg')}" for d in detail)[:300]
    return str(detail)[:300]


def post(url: str, env_key: str, timeout: tuple[int, int], sleep=time.sleep, **kwargs: Any):
    """POST with the service's key. Retries a server that is restarting (connection refused, 502/503)
    and a 500 once; never retries 400/401/422."""
    import requests

    tries_500 = 0
    for attempt in range(len(BACKOFF) + 1):
        try:
            r = requests.post(url, headers=_headers(env_key), timeout=timeout, **kwargs)
        except requests.ConnectionError as exc:  # refused / unreachable (a read timeout is not retried: it may still be working)
            if attempt == len(BACKOFF):
                raise ServerError(0, f"can't reach {url.rsplit('/', 1)[0]} (is this PC on the lab network?): {exc}") from exc
            sleep(BACKOFF[attempt])
            continue
        if r.status_code == 200:
            return r
        if r.status_code in (502, 503) and attempt < len(BACKOFF):
            sleep(BACKOFF[attempt])
            continue
        if r.status_code == 500 and tries_500 == 0:
            tries_500 += 1
            sleep(BACKOFF[0])
            continue
        detail = _detail(r)
        if r.status_code == 401:
            detail = f"the server refused the key ({detail}): check {env_key} in Settings"
        raise ServerError(r.status_code, detail)
    raise ServerError(503, "the server is still starting; try again in a few minutes")


class VoxCPMTTS(BaseTool):
    name = "voxcpm_tts"
    version = "0.2.0"
    tier = ToolTier.VOICE
    capability = "tts"
    provider = "voxcpm"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC  # repeatable with a fixed seed
    runtime = ToolRuntime.LOCAL  # the team's own servers on the lab network: free

    dependencies = [f"env:{ENV_TTS}"]
    install_instructions = INSTALL
    agent_skills = ["text-to-speech"]

    capabilities = ["text_to_speech", "voice_cloning", "word_timestamps"]
    supports = {
        "voice_cloning": True,
        "voice_selection": True,
        "word_timestamps": True,
        "long_text_chunking": True,
        "multilingual": False,
        "khmer": True,
    }
    best_for = [
        "Khmer narration with the team's fine-tuned voices (list_models shows them, e.g. opal); "
        "uses the default voice and voice clip from Settings when set",
        "a cloned voice from a clean 3-15 second reference clip",
        "word timings for Khmer subtitles and cuts (forced aligner), and checking a take says its script",
        "free takes, repeatable with a fixed seed",
    ]
    not_good_for = ["languages other than Khmer", "use outside the lab network", "several speakers in one request"]

    input_schema = {
        "type": "object",
        "properties": {
            "operation": {"type": "string", "enum": ["generate", "clone", "align", "list_models", "health"],
                          "default": "generate",
                          "description": "generate: speak text. clone: speak text in the voice of reference_audio. "
                                         "align: word timings for an existing audio file. list_models: the voices."},
            "text": {"type": "string", "description": "Khmer text to speak (or, for align, the whole transcript of the audio)."},
            "model": {"type": "string", "description": "Voice: 'base' or a fine-tuned voice from list_models. "
                                                       "Empty: the voice set in Settings, else the server's default."},
            "voice": {"type": "string", "description": "Alias for model."},
            "seed": {"type": "integer", "description": "Fixed seed: same text + seed = same take. Empty: a new take each time."},
            "normalize": {"type": "boolean", "default": True, "description": "Spell out numbers, dates and currency."},
            "split_sentences": {"type": "boolean",
                                "description": "Speak sentence by sentence (default: on for text over 200 characters)."},
            "cfg_value": {"type": "number", "minimum": 0.5, "maximum": 5.0, "description": "Guidance, default 2.0."},
            "inference_timesteps": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Default 10."},
            "reference_audio": {"type": "string", "description": "clone: path to clean speech of one speaker, 3-15 s "
                                                                 "(default: the team's reference clip from Settings)."},
            "use_default_reference": {"type": "boolean", "default": True,
                                      "description": "generate: when Settings has a reference clip, clone that voice. "
                                                     "False: plain voice, no cloning."},
            "denoise": {"type": "boolean", "default": True, "description": "clone: clean the reference first."},
            "audio_path": {"type": "string", "description": "align: the audio file to time."},
            "align": {"type": "boolean", "default": False,
                      "description": "generate/clone: also return word timings (needs the aligner settings)."},
            "output_path": {"type": "string", "description": ".wav (native, 48 kHz mono) or .mp3 (ffmpeg)."},
        },
    }

    resource_profile = ResourceProfile(cpu_cores=1, ram_mb=256, vram_mb=0, disk_mb=100, network_required=True)
    retry_policy = RetryPolicy(max_retries=0, retryable_errors=[])  # post() retries what is worth retrying
    idempotency_key_fields = ["operation", "text", "model", "voice", "seed", "normalize", "split_sentences",
                              "cfg_value", "inference_timesteps", "reference_audio", "denoise"]
    side_effects = ["writes an audio file to output_path", "calls the team's lab voice server"]
    user_visible_verification = ["Listen for misread words; with align, check avg_score and low-scoring words"]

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

            ok = requests.get(f"{base}/health", headers=_headers(ENV_TTS_KEY), timeout=3).ok
        except Exception:  # noqa: BLE001 - off the lab network, server down or starting
            ok = False
        VoxCPMTTS._health = (now, ok)
        return ok

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if self._reachable() else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    def estimate_runtime(self, inputs: dict[str, Any]) -> float:
        return 10.0 + len(inputs.get("text") or "") / 15.0

    # ------------------------------------------------------------------ calls
    def _health_info(self) -> dict[str, Any]:
        import requests

        r = requests.get(f"{_url(ENV_TTS)}/health", headers=_headers(ENV_TTS_KEY), timeout=TTS_TIMEOUT)
        if not r.ok:
            raise ServerError(r.status_code, _detail(r))
        return r.json()

    def _fields(self, inputs: dict[str, Any], text: str) -> dict[str, Any]:
        fields: dict[str, Any] = {"text": text, "normalize": bool(inputs.get("normalize", True))}
        model = inputs.get("model") or inputs.get("voice") or default_voice()
        if model:
            fields["model"] = str(model)
        split = inputs.get("split_sentences")
        fields["split_sentences"] = bool(split) if split is not None else len(text) > SPLIT_OVER
        if fields["split_sentences"]:
            fields["match_loudness"] = True
        for name in ("cfg_value", "inference_timesteps", "seed"):
            if inputs.get(name) is not None:
                fields[name] = inputs[name]
        return fields

    def _speak(self, text: str, inputs: dict[str, Any], clip: Path | None):
        base = _url(ENV_TTS)
        fields = self._fields(inputs, text)
        if clip is None:
            return post(f"{base}/tts", ENV_TTS_KEY, TTS_TIMEOUT, json=fields)
        form = {k: ("true" if v is True else "false" if v is False else str(v)) for k, v in fields.items()}
        form["denoise"] = "true" if inputs.get("denoise", True) else "false"
        with clip.open("rb") as fh:
            return post(f"{base}/tts/clone", ENV_TTS_KEY, TTS_TIMEOUT, data=form,
                        files={"reference_audio": (clip.name, fh, "application/octet-stream")})

    def _align(self, audio: bytes, text: str, normalize: bool = True, name: str = "take.wav") -> dict[str, Any]:
        base = _url(ENV_ALIGN)
        if not base:
            raise ServerError(0, f"{ENV_ALIGN} is not set: word timings need the aligner")
        form = {"text": text, "normalize": "true" if normalize else "false"}
        if tau() is not None:
            form["tau"] = str(tau())
        r = post(f"{base}/align", ENV_ALIGN_KEY, ALIGN_TIMEOUT, data=form,
                 files={"audio": (name, audio, "application/octet-stream")})
        return r.json()

    # ------------------------------------------------------------------ main
    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        op = inputs.get("operation") or "generate"
        start = time.time()
        if op == "health":
            VoxCPMTTS._health = None
            return ToolResult(success=True, data={
                "tts": self._reachable(), "tts_url_set": bool(_url(ENV_TTS)), "tts_key_set": bool(_headers(ENV_TTS_KEY)),
                "align_url_set": bool(_url(ENV_ALIGN)), "align_key_set": bool(_headers(ENV_ALIGN_KEY)), "tau": tau(),
                "default_voice": default_voice(), "voice_clip_set": bool(default_reference()),
                "voice_clip_found": bool(default_reference() and default_reference().is_file())})
        if op == "align":
            return self._run_align(inputs, start)
        if not _url(ENV_TTS):
            return ToolResult(success=False, error=f"{ENV_TTS} is not set. {INSTALL}")
        if op == "list_models":
            try:
                info = self._health_info()
            except Exception as exc:  # noqa: BLE001
                return ToolResult(success=False, error=f"VoxCPM: {exc}")
            if "models" not in info:
                return ToolResult(success=False, error=f"the server didn't list its voices: check {ENV_TTS_KEY} in Settings")
            return ToolResult(success=True, data={"provider": "voxcpm", "models": info["models"],
                                                  "default_model": info.get("default_model"),
                                                  "sample_rate": info.get("sample_rate")})
        if op not in ("generate", "clone"):
            return ToolResult(success=False, error=f"unknown operation {op!r}")

        text = str(inputs.get("text") or "").strip()
        if not text:
            return ToolResult(success=False, error="text is required")
        clip = None
        if inputs.get("reference_audio"):
            clip = Path(str(inputs["reference_audio"]))
        elif op == "clone" or inputs.get("use_default_reference", True):
            clip = default_reference()
        if clip is not None and not clip.is_file():
            return ToolResult(success=False, error=f"the voice clip {clip} was not found (Settings > Lab voice, {ENV_REFERENCE})")
        if op == "clone" and clip is None:
            return ToolResult(success=False, error="clone needs reference_audio: clean speech of one speaker, 3-15 s")

        output = Path(inputs.get("output_path") or "voxcpm_tts.wav")
        suffix = output.suffix.lower() or ".wav"
        if suffix not in (".wav", ".mp3"):
            return ToolResult(success=False, error="output_path must end in .wav or .mp3")

        parts = split_text(text)
        takes: list[bytes] = []
        model_used = None
        try:
            for part in parts:
                r = self._speak(part, inputs, clip)
                if not r.content:
                    raise ServerError(500, "the server returned no audio")
                takes.append(r.content)
                model_used = r.headers.get("X-Model") or model_used
            wav_path = output if suffix == ".wav" else output.with_suffix(".wav")
            duration = join_wavs(takes, wav_path)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"VoxCPM failed: {exc}")

        data: dict[str, Any] = {
            "provider": "voxcpm", "operation": "clone" if clip else "generate",
            "model": model_used or inputs.get("model") or inputs.get("voice") or default_voice(),
            "voice_clip": clip.name if clip else None,
            "seed": inputs.get("seed"), "output": str(wav_path), "format": "wav",
            "duration_seconds": round(duration, 3), "requests": len(parts),
        }
        if inputs.get("align"):
            try:
                data["alignment"] = self._align_takes(takes, parts, bool(inputs.get("normalize", True)))
            except Exception as exc:  # noqa: BLE001 - the audio is fine; say why timings are missing
                data["alignment_error"] = str(exc)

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
            data.update(output=str(final), format="mp3")
        return ToolResult(success=True, data=data, artifacts=[str(final)], cost_usd=0.0,
                          duration_seconds=round(time.time() - start, 2), model=data["model"])

    def _align_takes(self, takes: list[bytes], parts: list[str], normalize: bool) -> dict[str, Any]:
        """Align each take with its text and lay the words on one timeline."""
        words: list[dict[str, Any]] = []
        scores: list[tuple[float, int]] = []
        aligned: list[str] = []
        offset = 0.0
        passed: bool | None = None
        for audio, text in zip(takes, parts):
            result = self._align(audio, text, normalize)
            for w in result.get("words") or []:
                w = dict(w)
                for k in ("start", "end", "actual_start", "actual_end"):
                    if isinstance(w.get(k), (int, float)):
                        w[k] = round(w[k] + offset, 3)
                words.append(w)
            if isinstance(result.get("avg_score"), (int, float)):
                scores.append((float(result["avg_score"]), int(result.get("num_words") or 1)))
            if result.get("passed") is not None:
                passed = bool(result["passed"]) if passed is None else passed and bool(result["passed"])
            aligned.append(str(result.get("text") or text))
            offset += wav_seconds(audio)
        total = sum(n for _, n in scores)
        avg = round(sum(s * n for s, n in scores) / total, 4) if total else None
        low = [w for w in words if isinstance(w.get("score"), (int, float)) and w["score"] < 0.5]
        return {"avg_score": avg, "passed": passed, "tau": tau(), "num_words": len(words), "text": " ".join(aligned),
                "words": words, "low_score_words": [{"text": w.get("text"), "actual_start": w.get("actual_start"),
                                                     "score": w.get("score")} for w in low[:20]]}

    def _run_align(self, inputs: dict[str, Any], start: float) -> ToolResult:
        audio = Path(str(inputs.get("audio_path") or ""))
        text = str(inputs.get("text") or "").strip()
        if not audio.is_file() or not text:
            return ToolResult(success=False, error="align needs audio_path (an existing audio file) and its whole transcript as text")
        if len(text) > MAX_ALIGN_CHARS:
            return ToolResult(success=False, error=f"text is over {MAX_ALIGN_CHARS} characters: align the recording in parts")
        try:
            timing = self._align(audio.read_bytes(), text, bool(inputs.get("normalize", True)), audio.name)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"VoxCPM align failed: {exc}")
        return ToolResult(success=True, data={"provider": "voxcpm", "operation": "align", "tau": tau(), **timing},
                          cost_usd=0.0, duration_seconds=round(time.time() - start, 2))

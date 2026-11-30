"""Google Gemini TTS through the BAZE API Gateway (one BAZE key, no Google account)."""

from __future__ import annotations

import re
import shutil
import subprocess
import time
import wave
from pathlib import Path
from typing import Any

from tools import baze_gateway as baze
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
from tools.provider_pricing import PriceQuoteRequired

MODELS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"]
DEFAULT_MODEL = MODELS[0]
DEFAULT_VOICE = "Aoede"
MAX_CHARS = 4000
SAMPLE_RATE = 24000  # BAZE returns raw PCM: 24 kHz, mono, s16le, no header

VOICES = {
    "female": ["Aoede", "Achernar", "Autonoe", "Callirrhoe", "Despina", "Erinome", "Gacrux", "Kore",
               "Laomedeia", "Leda", "Pulcherrima", "Sulafat", "Vindemiatrix", "Zephyr"],
    "male": ["Achird", "Algenib", "Algieba", "Alnilam", "Charon", "Enceladus", "Fenrir", "Iapetus", "Orus",
             "Puck", "Rasalgethi", "Sadachbia", "Sadaltager", "Schedar", "Umbriel", "Zubenelgenubi"],
}
ALL_VOICES = {v for group in VOICES.values() for v in group}
SOUND_TAGS = ["<laugh>", "<giggle>", "<chuckle>", "<sigh>", "<breath>", "<gasp>", "<cough>", "<yawn>",
              "<whispers>", "<short pause>", "<long pause>"]


def split_text(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Split on paragraph, then sentence, then word boundaries so every chunk is <= limit."""
    text = text.strip()
    if len(text) <= limit:
        return [text]
    pieces = re.split(r"(?<=[.!?。！？])\s+|\n{2,}", text)
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        while len(piece) > limit:  # a single overlong sentence: cut at the last space
            cut = piece.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            if current:
                chunks.append(current)
                current = ""
            chunks.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        candidate = f"{current} {piece}".strip() if current else piece
        if len(candidate) <= limit:
            current = candidate
        else:
            chunks.append(current)
            current = piece
    if current:
        chunks.append(current)
    return chunks


def write_wav(path: Path, pcm: bytes) -> float:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)
    return len(pcm) / (2 * SAMPLE_RATE)


class BazeTTS(BaseTool):
    name = "baze_tts"
    version = "0.1.0"
    tier = ToolTier.VOICE
    capability = "tts"
    provider = "baze"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC
    runtime = ToolRuntime.API

    dependencies = [f"env:{baze.ENV_KEY}"]
    install_instructions = baze.INSTALL
    agent_skills = ["baze-gateway"]

    capabilities = ["text_to_speech", "multi_speaker", "style_instructions", "sound_tags"]
    supports = {
        "multi_speaker": True,
        "style_control": True,
        "voice_selection": True,
        "long_text_chunking": True,
        "multilingual": True,
    }
    best_for = [
        "expressive Gemini narration steered by plain-language instructions, on a BAZE key",
        "two-voice dialogue (podcast banter, interviews) in one request",
        "Korean and English narration",
    ]
    not_good_for = ["more than 2 speakers per request", "word-level timestamps", "voice cloning", "offline use"]

    input_schema = {
        "type": "object",
        "properties": {
            "operation": {"type": "string", "enum": ["generate", "list_voices"], "default": "generate"},
            "text": {"type": "string", "description": "Text to speak. Longer than 4000 chars is split and joined."},
            "model_id": {"type": "string", "enum": MODELS, "default": DEFAULT_MODEL},
            "voice": {"type": "string", "description": f"Gemini voice name, default {DEFAULT_VOICE}."},
            "voice_id": {"type": "string", "description": "Alias for voice (tts_selector convention)."},
            "instructions": {"type": "string", "maxLength": 4000,
                             "description": "Delivery style in plain language (gemini-3.8-flash-tts only)."},
            "style": {"type": "string", "description": "Used as instructions when instructions is not given."},
            "turns": {
                "type": "array",
                "items": {"type": "object", "required": ["speaker", "text"],
                          "properties": {"speaker": {"type": "string"}, "text": {"type": "string"}}},
                "description": "Dialogue lines; needs speakers.",
            },
            "speakers": {
                "type": "array",
                "maxItems": 2,
                "items": {"type": "object", "required": ["speaker", "voice"],
                          "properties": {"speaker": {"type": "string"}, "voice": {"type": "string"}}},
            },
            "output_path": {"type": "string", "description": ".wav (native) or .mp3 (converted with ffmpeg)."},
        },
    }

    resource_profile = ResourceProfile(cpu_cores=1, ram_mb=256, vram_mb=0, disk_mb=50, network_required=True)
    retry_policy = RetryPolicy(max_retries=2, retryable_errors=["rate_limit", "timeout"])
    idempotency_key_fields = ["text", "model_id", "voice", "voice_id", "instructions", "style", "turns", "speakers"]
    side_effects = ["writes an audio file to output_path", "calls the BAZE API Gateway (spends credits)"]
    user_visible_verification = ["Listen for read-aloud stage directions, wrong voice, or clipped chunk joins"]

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if baze.api_key() else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        if inputs.get("operation") == "list_voices":
            return 0.0
        raise PriceQuoteRequired(
            "BAZE bills Gemini TTS per input/output token in credits at a daily exchange rate; "
            "the X-Billing header reports the actual charge"
        )

    def estimate_runtime(self, inputs: dict[str, Any]) -> float:
        return 10.0 + len(inputs.get("text") or "") / 100.0

    # ------------------------------------------------------------------
    def build_requests(self, inputs: dict[str, Any]) -> list[dict[str, Any]]:
        model = inputs.get("model_id") or inputs.get("model") or DEFAULT_MODEL
        if model not in MODELS:
            raise ValueError(f"Unknown BAZE TTS model {model!r}; use one of {MODELS}")
        instructions = inputs.get("instructions")
        if not instructions and isinstance(inputs.get("style"), str):
            instructions = inputs["style"]
        if instructions and model != "gemini-3.8-flash-tts":
            raise ValueError("instructions are only supported by gemini-3.8-flash-tts")
        if instructions and len(instructions) > MAX_CHARS:
            raise ValueError(f"instructions exceed {MAX_CHARS} characters")

        base: dict[str, Any] = {"model": model}
        if instructions:
            base["instructions"] = instructions

        turns = inputs.get("turns")
        if turns:
            if inputs.get("text"):
                raise ValueError("Provide text or turns, not both")
            speakers = inputs.get("speakers") or []
            mapping = {s["speaker"]: s["voice"] for s in speakers}
            if len(mapping) != len(speakers) or not mapping:
                raise ValueError("speakers must list each speaker once")
            if len(mapping) > 2:
                raise ValueError("BAZE Gemini TTS supports at most 2 speakers per request")
            missing = {t["speaker"] for t in turns} - set(mapping)
            if missing:
                raise ValueError(f"turns use speakers without a voice: {sorted(missing)}")
            lines = []
            for turn in turns:
                body = " ".join(str(turn["text"]).split())  # one line per turn
                lines.append(f"{turn['speaker']}: {body}")
            chunks, current = [], []
            for line in lines:
                if len(line) > MAX_CHARS:
                    raise ValueError(f"a single dialogue turn exceeds {MAX_CHARS} characters; split it")
                if current and len("\n".join(current + [line])) > MAX_CHARS:
                    chunks.append(current)
                    current = []
                current.append(line)
            chunks.append(current)
            return [{**base, "input": "\n".join(c), "speakers": mapping} for c in chunks]

        text = str(inputs.get("text") or "").strip()
        if not text:
            raise ValueError("text is required")
        voice = inputs.get("voice") or inputs.get("voice_id") or DEFAULT_VOICE
        return [{**base, "input": chunk, "voice": voice} for chunk in split_text(text)]

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        if inputs.get("operation") == "list_voices":
            return ToolResult(success=True, data={"provider": "baze", "models": MODELS, "voices": VOICES,
                                                  "default_voice": DEFAULT_VOICE, "sound_tags": SOUND_TAGS})
        if not baze.api_key():
            return ToolResult(success=False, error=f"{baze.ENV_KEY} not set. " + self.install_instructions)
        start = time.time()
        try:
            requests_ = self.build_requests(inputs)
        except (ValueError, KeyError, TypeError) as exc:
            return ToolResult(success=False, error=str(exc))

        output = Path(inputs.get("output_path") or "baze_tts.wav")
        suffix = output.suffix.lower() or ".wav"
        if suffix not in {".wav", ".mp3"}:
            return ToolResult(success=False, error="output_path must end in .wav or .mp3")

        pcm = bytearray()
        input_tokens = output_tokens = 0
        cost = 0.0
        billings: list[Any] = []
        try:
            for payload in requests_:
                audio, headers = baze.request_binary("audio/speech", json=payload, timeout=180)
                if not audio:
                    raise baze.BazeError(502, "empty", "BAZE returned no audio")
                pcm.extend(audio)
                lower = {k.lower(): v for k, v in headers.items()}
                input_tokens += int(lower.get("x-input-tokens") or 0)
                output_tokens += int(lower.get("x-output-tokens") or 0)
                billing = baze.billing_from_header(headers)
                if billing:
                    billings.append(billing)
                    cost += baze.billed_usd({"billing": billing}) or 0.0
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"BAZE TTS failed: {exc}")

        wav_path = output if suffix == ".wav" else output.with_suffix(".wav")
        duration = write_wav(wav_path, bytes(pcm))
        final = wav_path
        if suffix == ".mp3":
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                return ToolResult(success=False, artifacts=[str(wav_path)],
                                  error="ffmpeg is needed for .mp3 output; the .wav was kept")
            proc = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(wav_path), "-q:a", "2", str(output)],
                                  capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                return ToolResult(success=False, artifacts=[str(wav_path)], error=f"ffmpeg failed: {proc.stderr[-500:]}")
            wav_path.unlink(missing_ok=True)
            final = output

        voice = requests_[0].get("voice") or requests_[0].get("speakers")
        return ToolResult(
            success=True,
            data={
                "provider": "baze",
                "model": requests_[0]["model"],
                "voice": voice,
                "output": str(final),
                "format": suffix.lstrip("."),
                "sample_rate": SAMPLE_RATE,
                "duration_seconds": round(duration, 3),
                "chunks": len(requests_),
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "billing": billings or None,
                "cost_status": "billed" if billings else "unreported",
            },
            artifacts=[str(final)],
            cost_usd=cost,
            duration_seconds=round(time.time() - start, 2),
            model=requests_[0]["model"],
        )

"""Second-opinion script review and polish through the BAZE API Gateway.

The agent still owns the script. This tool asks another model (GPT, Gemini,
Claude, Qwen, ... via BAZE) to *review* a draft or *polish* it so it reads and
sounds more natural, and returns structured output for the agent to accept,
merge or reject. It never writes the script artifact itself.
"""

from __future__ import annotations

import json
import re
import time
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

DEFAULT_MODEL = "gpt-6.1-terra"
MAX_CHARS = 60_000

_SYSTEM = {
    "polish": (
        "You are a script editor for narrated video. Rewrite the draft so it sounds natural when spoken aloud: "
        "conversational rhythm, varied sentence length, concrete words, no filler, no clichés, easy to say in one "
        "breath per sentence. Keep every fact, number, name and claim exactly as given; never add new facts. "
        "Keep the original structure, section ids and approximate length (within 10%) unless the notes say otherwise. "
        "Write in the draft's language."
    ),
    "review": (
        "You are a script reviewer for narrated video. Find concrete problems a viewer would notice: unnatural or "
        "hard-to-say phrasing, unclear lines, weak hook, pacing, repetition, jargon, tonal breaks, claims that sound "
        "unsupported. Quote the exact text for each issue and propose a replacement. Do not rewrite the whole script."
    ),
}

_SCHEMAS = {
    "polish": {
        "name": "script_polish",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["polished", "changes"],
            "properties": {
                "polished": {"type": "string"},
                "changes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["before", "after", "why"],
                        "properties": {"before": {"type": "string"}, "after": {"type": "string"},
                                       "why": {"type": "string"}},
                    },
                },
            },
        },
    },
    "review": {
        "name": "script_review",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["overall", "score", "issues"],
            "properties": {
                "overall": {"type": "string"},
                "score": {"type": "number"},
                "issues": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["quote", "problem", "suggestion", "severity"],
                        "properties": {
                            "quote": {"type": "string"},
                            "problem": {"type": "string"},
                            "suggestion": {"type": "string"},
                            "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                        },
                    },
                },
            },
        },
    },
}


def _parse_json(content: str) -> dict[str, Any] | None:
    try:
        return json.loads(content)
    except (TypeError, json.JSONDecodeError):
        pass
    match = re.search(r"\{.*\}", content or "", re.S)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    return None


class BazeScriptReview(BaseTool):
    name = "baze_script_review"
    version = "0.1.0"
    tier = ToolTier.ANALYZE
    capability = "script_review"
    provider = "baze"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC
    runtime = ToolRuntime.API

    dependencies = [f"env:{baze.ENV_KEY}"]
    install_instructions = baze.INSTALL
    agent_skills = ["baze-gateway"]

    capabilities = ["review_script", "polish_script", "naturalize_narration", "second_opinion"]
    supports = {"structured_output": True, "model_choice": True, "multilingual": True}
    best_for = [
        "a second-model review of a narration draft before voice generation",
        "polishing narration so it sounds natural when spoken, keeping every fact",
    ]
    not_good_for = ["fact-checking (it cannot verify sources)", "writing the script from scratch"]

    input_schema = {
        "type": "object",
        "required": ["operation"],
        "properties": {
            "operation": {"type": "string", "enum": ["review", "polish", "list_models"]},
            "text": {"type": "string", "description": "Draft text. Or use script_path."},
            "script_path": {"type": "string", "description": "A .md/.txt draft or a script artifact JSON."},
            "model": {"type": "string", "default": DEFAULT_MODEL,
                      "description": "Any BAZE text model id, e.g. gpt-6.1-terra, gemini-3.7-flash, claude-sonnet-5, qwen3.8-max."},
            "notes": {"type": "string", "description": "Brief, tone, audience, voice, target duration, words to keep."},
            "language": {"type": "string", "description": "Output language when it differs from the draft."},
            "temperature": {"type": "number", "minimum": 0, "maximum": 2, "default": 0.6},
            "max_tokens": {"type": "integer", "minimum": 256, "maximum": 32000, "default": 8000},
            "output_path": {"type": "string", "description": "polish: also write the polished text here."},
        },
    }

    resource_profile = ResourceProfile(cpu_cores=1, ram_mb=256, vram_mb=0, disk_mb=10, network_required=True)
    retry_policy = RetryPolicy(max_retries=2, retryable_errors=["rate_limit", "timeout"])
    idempotency_key_fields = ["operation", "text", "script_path", "model", "notes", "language"]
    side_effects = ["sends the draft to the BAZE API Gateway (spends credits)", "polish may write output_path"]
    user_visible_verification = ["Read the changes list; accept, merge or reject each change before TTS"]

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if baze.api_key() else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        raise PriceQuoteRequired(
            "BAZE bills per-model token credits at a daily exchange rate; the response reports the actual charge"
        )

    def estimate_runtime(self, inputs: dict[str, Any]) -> float:
        return 45.0

    @staticmethod
    def _draft(inputs: dict[str, Any]) -> str:
        if inputs.get("text"):
            return str(inputs["text"])
        raw = inputs.get("script_path")
        if not raw:
            raise ValueError("text or script_path is required")
        path = Path(raw).expanduser()
        content = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            data = json.loads(content)
            sections = data.get("sections") if isinstance(data, dict) else None
            if isinstance(sections, list):
                lines = []
                for i, section in enumerate(sections):
                    if isinstance(section, dict):
                        sid = section.get("id") or f"s{i + 1}"
                        lines.append(f"[{sid}] {section.get('text') or section.get('narration') or ''}".rstrip())
                return "\n\n".join(lines)
        return content

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        if not baze.api_key():
            return ToolResult(success=False, error=f"{baze.ENV_KEY} not set. " + self.install_instructions)
        operation = inputs.get("operation")
        start = time.time()
        if operation == "list_models":
            try:
                return ToolResult(success=True, data={"provider": "baze", "models": baze.list_models("llm")})
            except Exception as exc:  # noqa: BLE001
                return ToolResult(success=False, error=str(exc))
        if operation not in _SYSTEM:
            return ToolResult(success=False, error=f"Unknown operation {operation!r}; use review, polish or list_models")

        try:
            draft = self._draft(inputs)
        except (OSError, ValueError) as exc:
            return ToolResult(success=False, error=str(exc))
        if not draft.strip():
            return ToolResult(success=False, error="Draft is empty")
        if len(draft) > MAX_CHARS:
            return ToolResult(success=False, error=f"Draft is {len(draft)} chars; split it (max {MAX_CHARS})")

        user = [f"DRAFT:\n<<<\n{draft}\n>>>"]
        if inputs.get("notes"):
            user.insert(0, f"NOTES: {inputs['notes']}")
        if inputs.get("language"):
            user.insert(0, f"OUTPUT LANGUAGE: {inputs['language']}")
        model = inputs.get("model") or DEFAULT_MODEL
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": _SYSTEM[operation] + " Reply with JSON only."},
                         {"role": "user", "content": "\n\n".join(user)}],
            "temperature": inputs.get("temperature", 0.6 if operation == "polish" else 0.3),
            "max_tokens": inputs.get("max_tokens", 8000),
            "response_format": {"type": "json_schema", "json_schema": _SCHEMAS[operation]},
        }
        try:
            try:
                body = baze.request("POST", "chat/completions", json=payload, timeout=180)
            except baze.BazeError as exc:
                if exc.status != 400:
                    raise
                payload.pop("response_format")  # some models reject json_schema; fall back to plain JSON
                body = baze.request("POST", "chat/completions", json=payload, timeout=180)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"BAZE {operation} failed: {exc}")

        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return ToolResult(success=False, error="BAZE returned no message content")
        parsed = _parse_json(content)
        if parsed is None:
            return ToolResult(success=False, data={"raw": content}, error="Model reply was not valid JSON")

        artifacts: list[str] = []
        if operation == "polish" and inputs.get("output_path") and parsed.get("polished"):
            out = Path(inputs["output_path"]).expanduser()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(parsed["polished"], encoding="utf-8")
            artifacts.append(str(out))

        return ToolResult(
            success=True,
            data={"provider": "baze", "model": model, "operation": operation, **parsed,
                  "usage": body.get("usage"), "advisory": True},
            artifacts=artifacts,
            cost_usd=baze.billed_usd(body) or 0.0,
            duration_seconds=round(time.time() - start, 2),
            model=model,
        )

"""BAZE API Gateway image generation and editing (many providers behind one key)."""

from __future__ import annotations

import base64
import mimetypes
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

DEFAULT_MODEL = "gemini-3.1-flash-image-preview"
_POLL_INTERVAL = 3.0
_POLL_TIMEOUT = 300.0


def _to_data_url(path_str: str) -> str:
    path = Path(path_str).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"Input image not found: {path}")
    mime, _ = mimetypes.guess_type(path.name)
    return f"data:{mime or 'image/png'};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def _decode_image(url: str) -> tuple[bytes, str]:
    """Return (bytes, extension) from a data: URL or an http(s) URL."""
    if url.startswith("data:"):
        header, _, payload = url.partition(",")
        mime = header[5:].split(";")[0] or "image/png"
        ext = mimetypes.guess_extension(mime) or ".png"
        return base64.b64decode(payload), (".jpg" if ext == ".jpe" else ext)
    import requests

    response = requests.get(url, timeout=120, headers={"User-Agent": baze.USER_AGENT})
    response.raise_for_status()
    suffix = Path(url.split("?")[0]).suffix.lower()
    return response.content, suffix if suffix in {".png", ".jpg", ".jpeg", ".webp"} else ".png"


class BazeImage(BaseTool):
    name = "baze_image"
    version = "0.1.0"
    tier = ToolTier.GENERATE
    capability = "image_generation"
    provider = "baze"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC
    runtime = ToolRuntime.API

    dependencies = [f"env:{baze.ENV_KEY}"]
    install_instructions = baze.INSTALL
    agent_skills = ["baze-gateway"]

    capabilities = ["generate_image", "edit_image", "text_to_image", "image_to_image", "multi_reference"]
    supports = {
        "image_edit": True,
        "multiple_outputs": True,
        "aspect_ratio": True,
        "reference_image": True,
        "multiple_reference_images": True,
        "model_choice": True,
    }
    best_for = [
        "one key for many image models (GPT Image, Gemini / Nano Banana, Seedream, FLUX, Ideogram, Recraft, Qwen)",
        "reference-conditioned edits and character consistency with input_images",
        "cheap drafts (fal-ai/fast-sdxl, z-image-turbo) before a premium final",
    ]
    not_good_for = ["offline generation", "seeded reproducibility"]

    input_schema = {
        "type": "object",
        "required": ["prompt"],
        "properties": {
            "prompt": {"type": "string"},
            "model": {
                "type": "string",
                "default": DEFAULT_MODEL,
                "description": (
                    "Any BAZE image model id, e.g. gpt-image-2, gemini-nano-banana-2.1, "
                    "gemini-3.1-flash-image-preview, gemini-3-pro-image-preview, bytedance/seedream-5-5, "
                    "fal-ai/flux-2-pro, fal-ai/ideogram/v3, fal-ai/recraft/v4/text-to-image, qwen-image-3.0, "
                    "z-image-turbo, fal-ai/fast-sdxl. operation=list_models shows what your org has enabled."
                ),
            },
            "operation": {"type": "string", "enum": ["generate", "list_models"], "default": "generate"},
            "aspect_ratio": {"type": "string", "enum": ["1:1", "16:9", "9:16", "4:3"]},
            "quality": {"type": "string", "description": "Provider-specific: standard/hd, or low/medium/high for gpt-image-2."},
            "image_size": {"type": "string", "description": "Provider-specific, e.g. 1024x1024 or Google 1K/2K/4K."},
            "number_of_images": {"type": "integer", "minimum": 1, "maximum": 4, "default": 1},
            "reference_image_paths": {"type": "array", "items": {"type": "string"},
                                      "description": "Local images sent as input_images (edit / reference)."},
            "reference_image_urls": {"type": "array", "items": {"type": "string"}},
            "output_path": {"type": "string"},
        },
    }

    resource_profile = ResourceProfile(cpu_cores=1, ram_mb=512, vram_mb=0, disk_mb=100, network_required=True)
    retry_policy = RetryPolicy(max_retries=2, retryable_errors=["rate_limit", "timeout"])
    idempotency_key_fields = ["prompt", "model", "aspect_ratio", "quality", "image_size", "number_of_images",
                              "reference_image_paths", "reference_image_urls"]
    side_effects = ["writes image file(s) to output_path", "calls the BAZE API Gateway (spends credits)"]
    user_visible_verification = ["Inspect generated image(s) for composition, text rendering and reference fidelity"]

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if baze.api_key() else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        raise PriceQuoteRequired(
            "BAZE bills per-model credits at a daily exchange rate; the response's billing block "
            "reports the actual charge (cost_usd)"
        )

    def estimate_runtime(self, inputs: dict[str, Any]) -> float:
        return 30.0

    def _payload(self, inputs: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {"model": inputs.get("model") or DEFAULT_MODEL, "prompt": inputs["prompt"]}
        for key in ("aspect_ratio", "quality", "image_size", "number_of_images"):
            if inputs.get(key):
                payload[key] = inputs[key]
        refs = list(inputs.get("reference_image_urls") or [])
        refs += [_to_data_url(p) for p in inputs.get("reference_image_paths") or []]
        if refs:
            payload["input_images"] = refs
        return payload

    @staticmethod
    def _paths(output_path: str | None, count: int, ext: str) -> list[Path]:
        base = Path(output_path) if output_path else Path("baze_image")
        suffix = base.suffix or ext
        stem = base.with_suffix("") if base.suffix else base
        if count == 1:
            return [stem.with_suffix(suffix)]
        return [stem.parent / f"{stem.name}_{i + 1}{suffix}" for i in range(count)]

    def _poll(self, operation_id: str, model: str) -> dict[str, Any]:
        deadline = time.time() + _POLL_TIMEOUT
        while time.time() < deadline:
            body = baze.request("GET", f"images/generate/{operation_id}", params={"model": model}, timeout=60)
            status = str(body.get("status") or "").lower()
            if status == "completed" or body.get("data"):
                return body
            if status in {"failed", "error", "cancelled"}:
                raise baze.BazeError(500, status, str(body.get("error") or body))
            time.sleep(_POLL_INTERVAL)
        raise baze.BazeError(504, "timeout", f"operation {operation_id} not completed in {_POLL_TIMEOUT:.0f}s")

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        if not baze.api_key():
            return ToolResult(success=False, error=f"{baze.ENV_KEY} not set. " + self.install_instructions)
        start = time.time()
        if inputs.get("operation") == "list_models":
            try:
                models = baze.list_models("image")
            except Exception as exc:  # noqa: BLE001 - surface gateway errors verbatim
                return ToolResult(success=False, error=str(exc))
            return ToolResult(success=True, data={"provider": "baze", "models": models})

        try:
            payload = self._payload(inputs)
            body = baze.request("POST", "images/generate", json=payload, timeout=180)
            if body.get("operation_id") and not body.get("data"):
                body = self._poll(str(body["operation_id"]), payload["model"])
            items = body.get("data") or []
            urls = [item.get("url") for item in items if isinstance(item, dict) and item.get("url")]
            if not urls:
                return ToolResult(success=False, error="BAZE returned no images")
            decoded = [_decode_image(u) for u in urls]
            paths = self._paths(inputs.get("output_path"), len(decoded), decoded[0][1])
            for (blob, _), path in zip(decoded, paths):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(blob)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"BAZE image generation failed: {exc}")

        outputs = [str(p) for p in paths]
        return ToolResult(
            success=True,
            data={
                "provider": "baze",
                "model": payload["model"],
                "prompt": inputs["prompt"],
                "output": outputs[0],
                "outputs": outputs,
                "images_generated": len(outputs),
                "credits_charged": body.get("credits_charged"),
                "billing": body.get("billing"),
            },
            artifacts=outputs,
            cost_usd=baze.billed_usd(body) or 0.0,
            duration_seconds=round(time.time() - start, 2),
            model=payload["model"],
        )

"""Shared HTTP client for the BAZE API Gateway (Mindlogic).

BAZE serves many providers' models behind one key at
``https://factchat-cloud.mindlogic.ai/v1/gateway``. OpenMontage uses it as a
*provider* for its own generation steps (images, script review/polish). It does
not reroute the coding agent itself.
"""

from __future__ import annotations

import os
import time
from typing import Any

ENV_KEY = "BAZE_API_KEY"
ENV_BASE = "BAZE_BASE_URL"
DEFAULT_BASE = "https://factchat-cloud.mindlogic.ai/v1/gateway"
USER_AGENT = "OpenMontage/1.0"  # an empty User-Agent is blocked by the gateway's Cloudflare (1010)
INSTALL = (
    "Set BAZE_API_KEY to a BAZE API Gateway key (BAZE → API Gateway → create key; it is shown once). "
    "Optional: BAZE_BASE_URL for another deployment (keys only work on the deployment that issued them)."
)


class BazeError(RuntimeError):
    def __init__(self, status: int, code: Any, message: str):
        super().__init__(f"BAZE {status} ({code}): {message}")
        self.status = status
        self.code = code
        self.message = message


def api_key() -> str | None:
    return os.environ.get(ENV_KEY) or None


def base_url() -> str:
    return (os.environ.get(ENV_BASE) or DEFAULT_BASE).rstrip("/")


def _headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": USER_AGENT}


def _raise_for(response: Any) -> None:
    if response.status_code < 400:
        return
    code: Any = response.status_code
    message = getattr(response, "text", "") or getattr(response, "reason", "")
    try:
        body = response.json()
        detail = body.get("detail") if isinstance(body, dict) else None
        if isinstance(detail, dict):
            code = detail.get("code", code)
            message = detail.get("message", message)
        elif isinstance(detail, str):
            message = detail
        elif isinstance(body, dict) and isinstance(body.get("error"), dict):
            code = body["error"].get("code", code)
            message = body["error"].get("message", message)
    except ValueError:
        pass
    raise BazeError(response.status_code, code, str(message)[:500])


def request(method: str, path: str, *, json: dict[str, Any] | None = None, params: dict[str, Any] | None = None,
            timeout: float = 120, retries: int = 2) -> dict[str, Any]:
    """Call the gateway; retries 429 (honouring Retry-After) and transient 5xx."""
    import requests

    key = api_key()
    if not key:
        raise BazeError(401, "no_key", "BAZE_API_KEY not set. " + INSTALL)
    url = f"{base_url()}/{path.strip('/')}/"
    attempt = 0
    while True:
        response = requests.request(method, url, headers=_headers(key), json=json, params=params, timeout=timeout)
        if response.status_code in (429, 500, 502, 503) and attempt < retries:
            attempt += 1
            retry_after = response.headers.get("Retry-After") if hasattr(response, "headers") else None
            try:
                delay = float(retry_after) if retry_after else 2.0 * attempt
            except ValueError:
                delay = 2.0 * attempt
            time.sleep(min(delay, 30.0))
            continue
        _raise_for(response)
        return response.json()


def request_binary(path: str, *, json: dict[str, Any], timeout: float = 180,
                   retries: int = 2) -> tuple[bytes, dict[str, str]]:
    """POST and return (raw body, headers) for binary endpoints such as audio/speech."""
    import requests

    key = api_key()
    if not key:
        raise BazeError(401, "no_key", "BAZE_API_KEY not set. " + INSTALL)
    url = f"{base_url()}/{path.strip('/')}/"
    attempt = 0
    while True:
        response = requests.request("POST", url, headers=_headers(key), json=json, timeout=timeout)
        if response.status_code in (429, 500, 502, 503) and attempt < retries:
            attempt += 1
            retry_after = response.headers.get("Retry-After")
            try:
                delay = float(retry_after) if retry_after else 2.0 * attempt
            except ValueError:
                delay = 2.0 * attempt
            time.sleep(min(delay, 30.0))
            continue
        _raise_for(response)
        return response.content, dict(response.headers or {})


def billing_from_header(headers: dict[str, str]) -> dict[str, Any] | None:
    """Parse the X-Billing header (JSON, possibly base64-encoded) sent with binary responses."""
    import base64
    import json as _json

    raw = next((v for k, v in (headers or {}).items() if k.lower() == "x-billing"), None)
    if not raw:
        return None
    for candidate in (raw,):
        try:
            return _json.loads(candidate)
        except ValueError:
            pass
        try:
            return _json.loads(base64.b64decode(candidate).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            pass
    return {"raw": raw}


def billed_usd(body: dict[str, Any]) -> float | None:
    """Read the actual charge from a gateway response's billing block, if present."""
    billing = body.get("billing") if isinstance(body, dict) else None
    if isinstance(billing, dict) and billing.get("cost_usd") is not None:
        try:
            return float(billing["cost_usd"])
        except (TypeError, ValueError):
            return None
    return None


def list_models(model_type: str | None = None) -> list[str]:
    body = request("GET", "models", params={"type": model_type} if model_type else None, timeout=30)
    items = body.get("data", body) if isinstance(body, dict) else body
    ids: list[str] = []
    for item in items or []:
        if isinstance(item, dict) and item.get("id"):
            ids.append(str(item["id"]))
        elif isinstance(item, str):
            ids.append(item)
    return ids

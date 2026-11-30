"""Test one provider setting, in its own process, with the app-kept settings loaded.

    python -m desktop.provider_check BAZE_API_KEY     -> one JSON line: {"ok", "detail", "tools"}

Free checks only: nothing here generates anything or spends credits. A provider with a free
"who am I / list models" call gets that live check (``LIVE``); every other key gets the tools'
own readiness check (is the key there, are their programs installed).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _baze() -> str:
    from tools import baze_gateway

    models = baze_gateway.list_models()
    return f"BAZE answered: {len(models)} models available"


LIVE = {"BAZE_API_KEY": _baze}


def check(key: str) -> dict:
    from desktop import secrets

    secrets.apply()
    if not os.environ.get(key):
        return {"ok": False, "detail": f"{key} is not set", "tools": []}
    from tools.base_tool import ToolStatus
    from tools.tool_registry import registry

    registry.discover()
    tools = []
    for name, tool in sorted(registry._tools.items()):  # noqa: SLF001
        if f"env:{key}" not in (getattr(tool, "dependencies", None) or []):
            continue
        try:
            status = tool.get_status()
            reason = ""
            if status != ToolStatus.AVAILABLE:
                try:
                    tool.check_dependencies()
                except Exception as exc:  # noqa: BLE001
                    reason = str(exc)[:200]
            tools.append({"name": name, "available": status == ToolStatus.AVAILABLE, "reason": reason})
        except Exception as exc:  # noqa: BLE001
            tools.append({"name": name, "available": False, "reason": str(exc)[:200]})
    live = LIVE.get(key)
    if live:
        try:
            detail = live()
            ok = True
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": f"The provider refused the key: {str(exc)[:300]}", "tools": tools}
    else:
        ready = [t["name"] for t in tools if t["available"]]
        ok = bool(ready) or not tools
        detail = (f"Ready: {', '.join(ready)}" if ready else "No tool uses this setting directly"
                  if not tools else "Set, but no tool is ready: see the reasons")
        detail += " (the key itself is checked on the first real call)" if ok and tools else ""
    return {"ok": ok, "detail": detail, "tools": tools}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    sys.path.insert(0, str(REPO))
    os.chdir(REPO)
    try:
        result = check(argv[0])
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"[:400], "tools": []}
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

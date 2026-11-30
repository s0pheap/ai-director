"""Run one OpenMontage tool in its own process and write its result to a file.

    python desktop/tool_call.py <tool name> <inputs.json> <result.json>

Started by the MCP server for every tool call, so a call behaves exactly as when an agent ran the
registry itself: its own process and imports, the repo as working directory. Whatever the tool
prints goes to the call's log, never into the result or the MCP pipe.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sys
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def write_result(path: Path, payload: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


def run(name: str, inputs: dict) -> dict:
    from tools.tool_registry import registry

    registry.discover()
    tool = registry.get(name)
    if tool is None:
        return {"success": False, "error": f"no tool is called {name!r}"}
    try:
        tool.check_dependencies()
    except Exception as exc:  # noqa: BLE001 - say what is missing instead of failing inside the tool
        return {"success": False, "error": f"{name} cannot run on this computer: {exc}"}
    schema = getattr(tool, "input_schema", None) or {}
    missing = [k for k in schema.get("required") or [] if k not in inputs]
    if missing:
        return {"success": False, "error": f"{name} needs these inputs: {', '.join(missing)}",
                "input_schema": schema}
    result = tool.execute(inputs)
    if dataclasses.is_dataclass(result):
        payload = dataclasses.asdict(result)
    elif isinstance(result, dict) and "success" in result:
        payload = dict(result)
    else:
        payload = {"success": True, "data": result}
    payload["success"] = bool(payload.get("success"))
    return {k: v for k, v in payload.items() if k == "success" or not _empty(v)}


def _empty(value) -> bool:
    return value is None or (isinstance(value, (list, dict, str, tuple)) and len(value) == 0)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    name, inputs_path, result_path = argv[0], Path(argv[1]), Path(argv[2])
    here = str(Path(__file__).resolve().parent)  # as a script, desktop/ is first on sys.path; the repo goes there
    sys.path[:] = [p for p in sys.path if not p or os.path.abspath(p) != here]
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    os.chdir(REPO)
    from desktop import secrets

    secrets.apply()  # the provider keys, for this tool process only
    try:
        payload = run(name, json.loads(inputs_path.read_text(encoding="utf-8")))
    except Exception as exc:  # noqa: BLE001
        payload = {"success": False, "error": f"{type(exc).__name__}: {exc}",
                   "traceback": traceback.format_exc().strip().splitlines()[-12:]}
    write_result(result_path, payload)
    return 0 if payload.get("success") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

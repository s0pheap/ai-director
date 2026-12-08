"""Scene changes made in the Timeline tab: a draft on this PC, then one message to the agent.

The page never changes the production's files. A draft says what should be different from the scenes
the timeline shows (desktop/timeline.py): the same list in the order the person wants, each entry
pointing at the scene it came ``from`` (its place in the list; None for a new one) and holding only
what they changed: ``words``, ``seconds``, ``note`` or ``removed``. It lives with the project's chat,
so deleting the project deletes it, and it goes when it is sent.

The draft belongs to one video and one list of scenes. When the agent has made other scenes since
then, its scene numbers mean nothing any more: it is ``stale``, can be read but not sent.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from desktop.inbox import _write_atomic

FILE = "scene-draft.json"
MAX_SCENES = 200
MAX_WORDS = 4000
MAX_NOTE = 2000
MIN_SECONDS, MAX_SECONDS = 0.5, 600.0
MAX_MESSAGE = 14_000  # the message is an argument of the agent's command line, which Windows keeps short


class DraftError(ValueError):
    """Something the person can put right; the text is shown to them."""


# ---------------------------------------------------------------- the scenes a draft starts from
def _base(timeline: dict[str, Any]) -> list[dict[str, Any]]:
    return [{k: s[k] for k in ("id", "title", "start", "end", "words")} for s in timeline["scenes"]]


def _seconds(scene: dict[str, Any]) -> float:
    return round(scene["end"] - scene["start"], 1)


def _flat(text: str | None) -> str:
    return " ".join((text or "").split())


def _clean(items: Any, base: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The page's list, checked, with only what really differs from the scenes."""
    if not isinstance(items, list) or len(items) > MAX_SCENES or not all(isinstance(i, dict) for i in items):
        raise DraftError(f"scenes must be a list of at most {MAX_SCENES}")
    out, seen = [], set()
    for item in items:
        src = item.get("from")
        if src is not None:
            if type(src) is not int or not 0 <= src < len(base) or src in seen:
                raise DraftError("a scene is missing or there twice")
            seen.add(src)
        scene = base[src] if src is not None else None
        kept: dict[str, Any] = {"from": src}
        for key, limit in (("words", MAX_WORDS), ("note", MAX_NOTE)):
            value = item.get(key)
            if value is None:
                continue
            if not isinstance(value, str) or len(value) > limit:
                raise DraftError(f"{key}: text of at most {limit} characters")
            if _flat(value) != _flat(scene["words"] if scene and key == "words" else ""):
                kept[key] = value.strip()
        seconds = item.get("seconds")
        if seconds is not None:
            if type(seconds) not in (int, float) or not MIN_SECONDS <= seconds <= MAX_SECONDS:
                raise DraftError(f"a scene can be {MIN_SECONDS:g} to {MAX_SECONDS:g} seconds long")
            if scene is None or round(seconds, 1) != _seconds(scene):
                kept["seconds"] = round(float(seconds), 1)
        if scene is not None and item.get("removed") is True:
            kept["removed"] = True
        out.append(kept)
    if len(seen) != len(base):
        raise DraftError("a scene is missing or there twice")
    return out


def _moved(items: list[dict[str, Any]]) -> list[int]:
    """The fewest scenes that have to move to get this order (the rest is a longest rising run)."""
    order = [i["from"] for i in items if i["from"] is not None and not i.get("removed")]
    best: list[list[int]] = []
    for n, src in enumerate(order):
        before = max((best[k] for k in range(n) if order[k] < src), key=len, default=[])
        best.append([*before, src])
    stay = set(max(best, key=len, default=[]))
    return [src for src in order if src not in stay]


# ---------------------------------------------------------------- the message
def _clip(text: str, limit: int) -> str:
    text = _flat(text)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _clock(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02}"


def _changes(base: list[dict[str, Any]], items: list[dict[str, Any]]) -> tuple[list[str], list[int], str | None]:
    """Every change in words, which scenes moved, and what has to be put right before sending."""
    moved = _moved(items)
    lines: list[str] = []
    problem = None
    where = ""  # the place of the next scene, told by the one before it ("": the start)
    news = 0
    for item in items:
        src, note = item["from"], item.get("note")
        if src is None:
            news += 1
            name = f"New scene {news}"
            if not note and not item.get("words"):
                problem = problem or f"New scene {news} is empty. Say what it shows, or remove it."
            length = f", about {item['seconds']:g} s" if item.get("seconds") else ""
            lines.append(f"{name}, {where or 'at the start'}{length}: {note or 'you choose the picture.'}"
                         + (f"\nWords: “{item['words']}”" if item.get("words") else ""))
            where = f"after new scene {news}"
            continue
        scene = base[src]
        name = f"Scene {src + 1} “{_clip(scene['title'], 60)}” ({_clock(scene['start'])}–{_clock(scene['end'])})"
        if item.get("removed"):
            lines.append(f"{name}: remove it.")
            continue
        if src in moved:
            lines.append(f"{name}: move it to {where or 'the start'}.")
        if "words" in item:
            old = f"\nNow: “{_clip(scene['words'], 160)}”" if scene["words"] else ""
            lines.append(f"{name}: change the words to “{item['words']}”{old}" if item["words"]
                         else f"{name}: take the words out.{old}")
        if "seconds" in item:
            lines.append(f"{name}: make it about {item['seconds']:g} s long (now {_seconds(scene):g} s).")
        if note:
            lines.append(f"{name}: {note}")
        where = f"after scene {src + 1}"
    if items and all(i.get("removed") for i in items):
        problem = "At least one scene has to stay."
    return lines, moved, problem


def _order(items: list[dict[str, Any]]) -> str:
    out, news = [], 0
    for item in items:
        if item["from"] is None:
            news += 1
            out.append(f"new scene {news}")
        elif not item.get("removed"):
            out.append(str(item["from"] + 1))
    return ", ".join(out)


def _message(draft: dict[str, Any], lines: list[str], moved: list[int]) -> str:
    what = Path(draft["render"]).name if draft["render"] else "the planned scenes"
    text = f"Please make these changes to {what}:\n\n" + "\n".join("- " + line.replace("\n", "\n  ") for line in lines)
    if moved or any(i["from"] is None for i in draft["scenes"]):
        text += f"\n\nThe new order, by the numbers the scenes have now: {_order(draft['scenes'])}."
    return text


def context(timeline: dict[str, Any], draft: dict[str, Any]) -> str:
    """What the agent needs to know around the person's message (not shown as their words)."""
    render = draft["render"]
    ids = ", ".join(f"{n}={s['id']}" for n, s in enumerate(draft["base"], 1))
    about = f"Scene numbers, names and times are those of {render}" if render else "There is no video yet: the scenes are the scene plan's"
    if render and not timeline["matches"]:
        about += " as the scene plan has them, so the times are not exact: go by the content"
    return (
        "The person changed scenes in the app's Timeline tab and sent the list below. "
        f"{about}. Their ids in the project's files: {ids}.\n"
        "This is a revision of this production, not a new one. Change what the list asks for and what follows from it "
        "(voice, captions, timing, music length, transitions, the script, scene plan and edit artifacts), and keep "
        "everything else as it is. One spoken line can run over several scenes: keep voice and picture together. "
        "Follow the pipeline's approvals as usual. "
        + ("Render to a new file name in renders/ so the video they have now stays. " if render else "")
        + "If a change is unclear or can't be done, ask before you start.")


# ---------------------------------------------------------------- the draft file
def load(folder: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((folder / FILE).read_text(encoding="utf-8"))
        base = data["base"]
        for scene in base:
            if not isinstance(scene["id"], str) or not isinstance(scene["title"], str):
                return None
            _seconds(scene), _flat(scene["words"])
        if data["render"] is not None and not isinstance(data["render"], str):
            return None
        return {"render": data["render"], "base": base, "scenes": _clean(data["scenes"], base), "saved": float(data["saved"])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # none, or a file nobody can read any more
        return None


def clear(folder: Path) -> None:
    (folder / FILE).unlink(missing_ok=True)


def save(folder: Path, timeline: dict[str, Any], ids: Any, items: Any) -> dict[str, Any] | None:
    """Keep the page's list. ``ids`` are the scenes it was made from: others by now means it is too late."""
    base = _base(timeline)
    if ids != [s["id"] for s in base]:
        raise DraftError("The scenes are different now: the agent changed them. Look at the new ones first.")
    scenes = _clean(items, base)
    if scenes == [{"from": n} for n in range(len(base))]:  # everything is back as it was
        clear(folder)
        return None
    draft = {"render": timeline["render"]["path"] if timeline["render"] else None, "base": base, "scenes": scenes,
             "saved": time.time()}
    _write_atomic(folder / FILE, draft)
    return draft


def view(timeline: dict[str, Any], draft: dict[str, Any] | None) -> dict[str, Any] | None:
    """The draft for the page, seen from the video it shows now.

    ``state``: "here" (edit and send), "other" (made on another of the project's videos) or "stale"."""
    if draft is None:
        return None
    shown = timeline["render"]["path"] if timeline["render"] else None
    now = _base(timeline)
    if draft["render"] in (None, shown) and [s["id"] for s in draft["base"]] == [s["id"] for s in now]:
        state = "here"
        draft.update(render=shown, base=now, scenes=_clean(draft["scenes"], now))
    else:
        state = "other" if draft["render"] != shown and draft["render"] in timeline["renders"] else "stale"
    lines, moved, problem = _changes(draft["base"], draft["scenes"])
    message = _message(draft, lines, moved)
    if len(message) > MAX_MESSAGE:
        problem = problem or "That is too much for one message. Send some of the changes first, then the rest."
    if not lines:  # the agent has already done all of it
        return None
    return {"render": draft["render"], "state": state, "scenes": draft["scenes"], "moved": moved, "count": len(lines),
            "message": message, "problem": problem, "saved": draft["saved"],
            "rev": hashlib.sha1(message.encode("utf-8")).hexdigest()[:12]}

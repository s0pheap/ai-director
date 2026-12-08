"""Scene changes from the Timeline tab: kept as a draft, shown word for word, then sent to the agent once."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import desktop.server as srv
from desktop import scene_draft as sd
from desktop import timeline

H = {"X-OpenMontage": "1"}
URL = "/api/projects/film/scene-draft"


def shown(*ids, render="renders/a.mp4", renders=None, matches=True):
    return {"render": {"path": render} if render else None, "renders": renders or [r for r in [render] if r], "matches": matches,
            "scenes": [{"id": i, "title": i.title(), "start": n * 4.0, "end": n * 4.0 + 4, "words": f"Words of {i}"}
                       for n, i in enumerate(ids)]}


ABCD = shown("a", "b", "c", "d")
IDS = ["a", "b", "c", "d"]


def keep(folder, items, video=ABCD):
    return sd.view(video, sd.save(folder, video, [s["id"] for s in video["scenes"]], items))


def plain(n=4):
    return [{"from": i} for i in range(n)]


# ---------------------------------------------------------------- what counts as a change
def test_every_kind_of_change_is_in_the_message(tmp_path):
    items = plain()
    items[0].update(words="New “first” line")
    items[1].update(seconds=6, note="Darker sky.\nSlower.")
    items[2].update(removed=True, note="not worth saying any more")
    items.insert(1, {"from": None, "note": "The logo", "seconds": 2.5, "words": "Hello"})
    got = keep(tmp_path, items)
    assert got["message"] == """Please make these changes to a.mp4:

- Scene 1 “A” (0:00–0:04): change the words to “New “first” line”
  Now: “Words of a”
- New scene 1, after scene 1, about 2.5 s: The logo
  Words: “Hello”
- Scene 2 “B” (0:04–0:08): make it about 6 s long (now 4 s).
- Scene 2 “B” (0:04–0:08): Darker sky.
  Slower.
- Scene 3 “C” (0:08–0:12): remove it.

The new order, by the numbers the scenes have now: 1, new scene 1, 2, 4."""
    assert (got["count"], got["state"], got["problem"], got["moved"]) == (5, "here", None, [])


def test_only_the_scene_that_was_dragged_counts_as_moved(tmp_path):
    to_front = keep(tmp_path, [{"from": i} for i in (3, 0, 1, 2)])
    assert to_front["moved"] == [3] and "Scene 4 “D” (0:12–0:16): move it to the start." in to_front["message"]
    to_back = keep(tmp_path, [{"from": i} for i in (1, 2, 3, 0)])
    assert to_back["moved"] == [0] and "move it to after scene 4." in to_back["message"]
    # taking a scene out moves nothing, also when the removed one was dragged first
    assert keep(tmp_path, [{"from": 2, "removed": True}, {"from": 0}, {"from": 1}, {"from": 3}])["moved"] == []


def test_undoing_every_change_leaves_no_draft(tmp_path):
    assert keep(tmp_path, [{"from": 0, "note": "x"}, *plain()[1:]])["count"] == 1
    same = [{"from": 0, "words": " Words  of a\n", "seconds": 4.0, "note": "  "}, *plain()[1:]]
    assert keep(tmp_path, same) is None
    assert not (tmp_path / sd.FILE).exists() and sd.load(tmp_path) is None


def test_words_can_be_taken_out(tmp_path):
    assert "take the words out." in keep(tmp_path, [{"from": 0, "words": ""}, *plain()[1:]])["message"]


def test_what_has_to_be_put_right_before_sending(tmp_path):
    assert "New scene 1 is empty" in keep(tmp_path, [*plain(), {"from": None}])["problem"]
    assert "has to stay" in keep(tmp_path, [{**i, "removed": True} for i in plain()])["problem"]
    long = [{**i, "words": "x" * 3900} for i in plain()]
    assert "too much for one message" in keep(tmp_path, long)["problem"]


@pytest.mark.parametrize("items", [
    None, "x", [1], plain(3), plain(5), [{"from": 0}, *plain(3)], [{"from": True}, *plain()[1:]], [{"from": "0"}, *plain()[1:]],
    [{"from": 0, "words": 5}, *plain()[1:]], [{"from": 0, "words": "x" * 4001}, *plain()[1:]], [{"from": 0, "note": "x" * 2001}, *plain()[1:]],
    [{"from": 0, "seconds": 0}, *plain()[1:]], [{"from": 0, "seconds": float("nan")}, *plain()[1:]], [{"from": 0, "seconds": "4"}, *plain()[1:]],
    [*plain(), *({"from": None} for _ in range(200))],
])
def test_odd_lists_are_refused_and_keep_the_last_good_one(tmp_path, items):
    keep(tmp_path, [{"from": 0, "note": "good"}, *plain()[1:]])
    with pytest.raises(sd.DraftError):
        sd.save(tmp_path, ABCD, IDS, items)
    assert sd.load(tmp_path)["scenes"][0]["note"] == "good"


# ---------------------------------------------------------------- when the video changes meanwhile
def test_a_draft_follows_the_same_scenes_and_not_other_ones(tmp_path):
    keep(tmp_path, [{"from": 0, "note": "x"}, {"from": 1, "seconds": 9}, *plain()[2:]])
    later = shown(*IDS)
    later["scenes"][1]["end"] = later["scenes"][1]["start"] + 9  # the agent already made it that long
    assert sd.view(later, sd.load(tmp_path))["count"] == 1
    stale = sd.view(shown("a", "b", "c"), sd.load(tmp_path))
    assert stale["state"] == "stale" and "Scene 1 “A”" in stale["message"]  # still there to read
    two = shown("z", render="renders/b.mp4", renders=["renders/b.mp4", "renders/a.mp4"])
    assert sd.view(two, sd.load(tmp_path))["state"] == "other"
    with pytest.raises(sd.DraftError, match="different now"):
        sd.save(tmp_path, shown("a", "b", "c"), IDS, plain())


def test_changes_to_the_plan_still_fit_its_first_video(tmp_path):
    plan = shown(*IDS, render=None)
    assert "changes to the planned scenes" in keep(tmp_path, [{"from": 0, "note": "x"}, *plain()[1:]], plan)["message"]
    got = sd.view(ABCD, sd.load(tmp_path))
    assert got["state"] == "here" and got["render"] == "renders/a.mp4"


@pytest.mark.parametrize("text", ["", "[]", "{", '{"render": null, "base": [{}], "scenes": [], "saved": 1}',
                                  '{"render": 3, "base": [], "scenes": [], "saved": 1}'])
def test_a_broken_draft_file_is_no_draft(tmp_path, text):
    (tmp_path / sd.FILE).write_text(text)
    assert sd.load(tmp_path) is None


def test_the_agent_is_told_what_the_numbers_mean(tmp_path):
    keep(tmp_path, [{"from": 0, "note": "x"}, *plain()[1:]])
    said = sd.context(ABCD, sd.load(tmp_path))
    assert "1=a, 2=b, 3=c, 4=d" in said and "renders/a.mp4" in said and "new file name" in said and "not exact" not in said
    assert "not exact" in sd.context(shown(*IDS, matches=False), sd.load(tmp_path))


# ---------------------------------------------------------------- the app
class Worker:
    current, claude = None, ["claude"]

    def __init__(self):
        self.sent, self.refuse = [], False

    def busy(self, project): return None
    def refresh_tools(self): ...
    def apply_settings(self, **kw): ...
    def shutdown(self): ...

    def submit(self, session, text, context="", shown=None):
        if self.refuse:
            raise RuntimeError("A turn is already queued or running for this project")
        self.sent.append((text, context))
        return SimpleNamespace(id="t1")


@pytest.fixture
def app(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(srv, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(srv, "auth_status", lambda *a, **k: {"loggedIn": True, "message": None})
    real = timeline.duration_of
    monkeypatch.setattr(timeline, "duration_of", lambda p: 8.0 if p.suffix == ".mp4" else real(p))
    film = tmp_path / "projects" / "film"
    (film / "artifacts").mkdir(parents=True)
    (film / "renders").mkdir()
    (film / "renders" / "a.mp4").write_text("video")
    (film / "artifacts" / "scene_plan.json").write_text(json.dumps({"version": "1.0", "scenes": [
        {"id": i, "type": "generated", "description": i.title(), "start_seconds": n * 4, "end_seconds": n * 4 + 4}
        for n, i in enumerate(("one", "two"))]}))
    worker = Worker()
    with TestClient(srv.create_app(tmp_path / "state", worker=worker), base_url="http://127.0.0.1") as client:
        yield client, worker, film


def body(**first):
    return {"render": "renders/a.mp4", "ids": ["one", "two"], "scenes": [{"from": 0, **first}, {"from": 1}]}


def test_save_read_and_send_once(app):
    client, worker, film = app
    before = {p: p.read_bytes() for p in film.rglob("*") if p.is_file()}
    assert client.get(URL).json() == {"draft": None}
    assert client.put(URL, json=body(note="Darker")).status_code == 403  # writes need the app's header
    saved = client.put(URL, json=body(note="Darker"), headers=H).json()["draft"]
    assert client.get(URL).json()["draft"] == saved and saved["count"] == 1
    assert client.post(f"{URL}/send", json={"rev": "old"}, headers=H).status_code == 409
    assert client.post(f"{URL}/send", json={"rev": saved["rev"]}, headers=H).json() == {"ok": True, "turn": "t1"}
    (text, context), = worker.sent
    assert text == saved["message"] and "1=one, 2=two" in context
    assert client.get(URL).json() == {"draft": None}
    assert client.post(f"{URL}/send", json={"rev": saved["rev"]}, headers=H).status_code == 409
    assert len(worker.sent) == 1
    assert {p: p.read_bytes() for p in film.rglob("*") if p.is_file()} == before  # the production is never touched


def test_a_busy_agent_or_a_signed_out_one_keeps_the_draft(app, monkeypatch):
    client, worker, _ = app
    rev = client.put(URL, json=body(words="Hi"), headers=H).json()["draft"]["rev"]
    worker.refuse = True
    assert client.post(f"{URL}/send", json={"rev": rev}, headers=H).status_code == 409
    worker.refuse = False
    monkeypatch.setattr(srv, "auth_status", lambda *a, **k: {"loggedIn": False, "message": "signed out"})
    assert client.post(f"{URL}/send", json={"rev": rev}, headers=H).json()["detail"] == "signed out"
    assert client.get(URL).json()["draft"]["rev"] == rev and not worker.sent


def test_wrong_requests(app):
    client, worker, _ = app
    assert client.put(URL, json={**body(note="x"), "ids": ["one"]}, headers=H).status_code == 409
    assert client.put(URL, json={**body(note="x"), "render": "renders/gone.mp4"}, headers=H).status_code == 409
    assert client.put(URL, json={**body(note="x"), "render": 5}, headers=H).status_code == 409
    assert client.get("/api/projects/nope/scene-draft").status_code == 404
    rev = client.put(URL, json={**body(), "scenes": [{"from": 0}, {"from": 1}, {"from": None}]}, headers=H).json()["draft"]["rev"]
    assert "is empty" in client.post(f"{URL}/send", json={"rev": rev}, headers=H).json()["detail"]
    assert client.delete(URL, headers=H).json() == {"ok": True}
    assert client.get(URL).json() == {"draft": None} and not worker.sent

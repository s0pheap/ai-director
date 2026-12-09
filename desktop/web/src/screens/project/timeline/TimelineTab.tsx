// Timeline: the finished video with its scenes, captions, voice and music under it, in time.
// A click jumps to that moment. Before the first render it shows the plan and its pictures.
// "Edit scenes" swaps the tracks for a list of scenes to change; the agent makes the changes (SceneEditor.tsx).
// "Volume" balances the voice, the music and the rest; that is done here, without the agent (VolumePanel.tsx).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, errorText, urls } from "../../../api/client";
import type { Timeline, TimelineScene } from "../../../api/types";
import { useApp } from "../../../app/store";
import { Button, Empty, Frame, Icon, IconButton, Spinner, clock, useToast } from "../../../ui";
import { fileName, secs } from "../board/common";
import type { TabProps } from "../ProjectScreen";
import { DraftBar, SceneForm, SceneStrip, SendDialog } from "./SceneEditor";
import { Tracks } from "./Tracks";
import { VolumePanel } from "./VolumePanel";
import { useSceneDraft } from "./useSceneDraft";
import type { Item } from "./useSceneDraft";
import "./timeline.css";

/** "1:04.2" */
const exact = (t: number) => {
  const tenths = Math.floor(t * 10 + 0.001);
  return `${Math.floor(tenths / 600)}:${((tenths % 600) / 10).toFixed(1).padStart(4, "0")}`;
};

/** The scene playing at `t` (a short gap between two scenes belongs to the one before). */
function sceneAt(scenes: TimelineScene[], t: number): number {
  let at = -1;
  scenes.forEach((s, i) => {
    if (s.start <= t + 0.02) at = i;
  });
  return at;
}

export function TimelineTab({ project, board, reloadBoard }: TabProps) {
  const [render, setRender] = useState<string | null>(null); // null = the newest
  const [data, setData] = useState<Timeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [unplayable, setUnplayable] = useState(false);
  const [full, setFull] = useState(false);
  const [captionTrack, setCaptionTrack] = useState(0);
  const video = useRef<HTMLVideoElement>(null);
  const { go, refreshProjects } = useApp();
  const toast = useToast();
  const { draft, items, change, flush, clear, reset, saving, error: unsaved } = useSceneDraft(project, data);
  const [wantEdit, setEditing] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [volume, setVolume] = useState(false);
  const editing = wantEdit && !!data?.scenes.length && (!draft || draft.state === "here"); // not on scenes the changes aren't for

  // The board reloads on every file change; keep the same object when the timeline did not change.
  const load = useCallback(() => {
    let alive = true;
    api.timeline(project, render)
      .then((next) => {
        if (!alive) return;
        setError(null);
        setData((old) => (old && JSON.stringify(old) === JSON.stringify(next) ? old : next));
      })
      .catch((e) => alive && setError(errorText(e)));
    return () => void (alive = false);
  }, [project, render]);
  const hasFiles = !!board;
  useEffect(() => (hasFiles ? load() : undefined), [load, board, hasFiles]);

  const src = data?.render ? urls.version(urls.media(project, data.render.path), data.render.v) : null;
  useEffect(() => {
    setUnplayable(false);
    setPlaying(false);
    setNow(0);
  }, [src]);

  const total = data?.duration ?? 0;
  const seek = useCallback((t: number) => {
    const to = Math.max(0, Math.min(total, t));
    setNow(to);
    if (video.current) video.current.currentTime = to;
  }, [total]);
  const toggle = useCallback(() => {
    const v = video.current;
    if (!v) return;
    if (v.paused) v.play().catch(() => setPlaying(false));
    else v.pause();
  }, []);

  // Follow the video while it plays (smoothly; its own events keep the time right while the window is hidden).
  useEffect(() => {
    if (!playing) return;
    let id = requestAnimationFrame(function step() {
      if (video.current) setNow(video.current.currentTime);
      id = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(id);
  }, [playing]);
  useEffect(() => {
    const on = () => setFull(!!document.fullscreenElement && document.fullscreenElement === video.current);
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);

  const scenes = data?.scenes ?? [];
  const at = sceneAt(scenes, now);
  const jump = (i: number) => {
    if (scenes[i]) seek(scenes[i].start);
  };
  // like a music player: first back to the start of this scene, then to the one before
  const back = () => jump(at > 0 && now - scenes[at].start < 1 ? at - 1 : Math.max(0, at));

  // Space plays and pauses, the arrows step one second (five with Shift). Not while typing or on other parts.
  const keys = useRef<(e: KeyboardEvent) => void>(() => {});
  keys.current = (e) => {
    const el = e.target as HTMLElement | null;
    if (e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || !el?.closest) return;
    if (el !== document.body && !el.closest(".tl, .proj-tabs")) return;
    const slider = el instanceof HTMLInputElement && el.type === "range"; // it uses the arrows, not Space
    if ((el.closest("input, textarea, select, a") && !(slider && e.key === " ")) || document.querySelector(".modal-back")) return;
    if (e.key === " ") {
      e.preventDefault(); // also keeps a focused button from being pressed; Enter still presses it
      if (!e.repeat) toggle();
    } else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && total) {
      e.preventDefault();
      seek(now + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 5 : 1));
    }
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => keys.current(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  const pick = (item: Item | null) => {
    setSelected(item?.key ?? null);
    if (item?.from != null && scenes[item.from]) seek(scenes[item.from].start);
  };
  // Editing starts at the scene being watched; after that only a click picks another one, never the playhead.
  useEffect(() => {
    if (editing && items.length && !items.some((x) => x.key === selected)) {
      setSelected((items.find((x) => x.from === Math.max(0, at)) ?? items[0]).key);
    }
  }, [editing, items, selected, at]);
  const edit = () => {
    setSelected(null);
    setVolume(false);
    setEditing(true);
  };
  const louder = () => {
    setEditing(false);
    setVolume(!volume);
  };
  const savedSound = (path: string) => {
    setVolume(false);
    toast(`Saved as ${fileName(path)}.`);
    reloadBoard();
    if (render) setRender(null); // it is the newest now
    else load();
  };
  const askSend = () => {
    // null: the last change was just undone, so there is nothing to send
    flush().then((kept) => kept !== null && setSending(true)).catch((e) => toast(errorText(e), "bad"));
  };
  const send = async () => {
    if (!draft) return;
    await api.sendSceneDraft(project, draft.rev);
    reset();
    setSending(false);
    setEditing(false);
    refreshProjects();
    go({ view: "project", project, tab: "studio" }); // where the agent answers
  };
  const forget = () => {
    clear().then(() => toast("Changes cleared.")).catch((e) => toast(errorText(e), "bad"));
  };

  const captions = data?.captions[captionTrack] ?? data?.captions[0] ?? null;
  const scene = at >= 0 ? scenes[at] : null;
  const inTime = !!data && (data.matches || !data.render); // scene times and captions share one clock
  const said = useMemo(() => {
    if (!scene) return [];
    const lines = inTime && captions ? captions.items.filter((c) => {
      const mid = (c.start + c.end) / 2;
      return mid >= scene.start && mid < scene.end;
    }) : [];
    return lines.length ? lines.map((c) => c.text) : scene.narration ? [scene.narration] : [];
  }, [scene, captions, inTime]);

  if (!hasFiles || (data && !data.scenes.length && !data.render)) {
    return (
      <div className="tl">
        <Empty title="Nothing to show yet">The timeline appears once the scenes are planned, and plays once the video is made.</Empty>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="tl">
        {error
          ? <Empty title="The timeline didn't load" action={<Button icon="refresh" onClick={() => load()}>Try again</Button>}>{error}</Empty>
          : <div className="empty"><Spinner /></div>}
      </div>
    );
  }

  const length = data.render?.duration ?? null;
  const planned = data.planned;
  return (
    <div className="tl">
      <div className="tl-top">
        <div className="tl-screen">
          {src && !unplayable ? (
            <video key={src} ref={video} src={src} poster={urls.thumb(project, data.render!.path, 960)} playsInline preload="auto" controls={full}
              onClick={() => !full && toggle()} onPlay={() => setPlaying(true)} onPause={(e) => { setPlaying(false); setNow(e.currentTarget.currentTime); }} onEnded={() => setPlaying(false)}
              onTimeUpdate={(e) => !e.currentTarget.paused && setNow(e.currentTarget.currentTime)}
              onSeeked={(e) => full && setNow(e.currentTarget.currentTime)} onError={() => setUnplayable(true)} />
          ) : (
            <Still project={project} scene={scene} note={src ? "This video can't be played here." : "No video yet: this is the plan."} />
          )}
        </div>
        {volume && src ? (
          <VolumePanel key={src} project={project} render={data.render!.path} video={video} playable={!unplayable}
            onSaved={savedSound} onClose={() => setVolume(false)} />
        ) : editing
          ? <SceneForm data={data} items={items} selected={selected} onSelect={pick} onChange={change} />
          : <SceneInfo scene={scene} index={at} count={scenes.length} said={said} />}
      </div>

      <div className="tl-bar">
        <IconButton icon="prev" label="Previous scene" onClick={back} disabled={!scenes.length} />
        <IconButton icon={playing ? "pause" : "play"} label={playing ? "Pause (Space)" : "Play (Space)"} solid onClick={toggle} disabled={!src || unplayable} />
        <IconButton icon="skip" label="Next scene" onClick={() => jump(at + 1)} disabled={at + 1 >= scenes.length} />
        <span className="tl-clock">{exact(now)} <span>/ {exact(length ?? total)}</span></span>
        {src && !unplayable && (
          <IconButton icon="expand" size="sm" label="Full screen" onClick={() => void video.current?.requestFullscreen().catch(() => {})} />
        )}
        {data.renders.length > 1 && (
          <select className="select tl-pick" aria-label="Video" value={data.render?.path ?? ""} onChange={(e) => setRender(e.target.value)}>
            {data.renders.map((r) => <option key={r} value={r}>{fileName(r)}</option>)}
          </select>
        )}
        {data.captions.length > 1 && (
          <select className="select tl-pick" aria-label="Captions" value={captions?.path ?? ""}
            onChange={(e) => setCaptionTrack(Math.max(0, data.captions.findIndex((c) => c.path === e.target.value)))}>
            {data.captions.map((c) => <option key={c.path ?? c.name} value={c.path ?? ""}>{c.name}</option>)}
          </select>
        )}
        <span className="tl-save">
          {scenes.length > 0 && (editing
            ? <Button size="sm" icon="check" onClick={() => setEditing(false)}>Done editing</Button>
            : <Button size="sm" icon="film" disabled={!!draft && draft.state !== "here"} onClick={edit}
                title="Change the words, length or order of the scenes, then send it to the agent">Edit scenes</Button>)}
          {src && (
            <Button size="sm" icon="volume" aria-expanded={volume} onClick={louder}
              title="Make the voice or the music louder or quieter, without the agent">Volume</Button>
          )}
          {captions && (
            <a className="btn sm" download href={urls.exportFile(project, "captions.srt", data.render?.path, captions.path)}
              title="Save the captions as an .srt file">
              <Icon name="download" size={13} />Captions
            </a>
          )}
          {scenes.length > 0 && (
            <a className="btn sm" download href={urls.exportFile(project, "script.md", data.render?.path)}
              title="Save the scenes, their times and the words as a text file">
              <Icon name="download" size={13} />Script
            </a>
          )}
        </span>
      </div>

      {data.render && data.source === "plan" && !data.matches && (
        <p className="tl-warn">
          {length != null && planned != null
            ? `These are the planned scene times. The plan was ${Math.round(planned)} s and this video is ${Math.round(length)} s, so a scene may start before or after its mark.`
            : "These are the planned scene times, so a scene may start before or after its mark."}
        </p>
      )}

      <DraftBar draft={draft} editing={editing} saving={saving} error={unsaved} onEdit={edit} onSend={askSend} onClear={forget} onShow={setRender} />
      {editing
        ? <SceneStrip project={project} data={data} items={items} moved={draft?.moved ?? []} selected={selected} onSelect={pick} onChange={change} />
        : <Tracks project={project} data={data} captions={captions} now={now} current={at} playing={playing} onSeek={seek} />}
      {sending && draft && <SendDialog project={project} draft={draft} onClose={() => setSending(false)} onSend={send} />}
    </div>
  );
}

/** The picture of the scene under the playhead, when there is no video to play. */
function Still({ project, scene, note }: { project: string; scene: TimelineScene | null; note: string }) {
  const pic = scene?.visual ?? null;
  return (
    <div className="tl-still">
      <Frame src={pic ? urls.thumb(project, pic, 960) : null} alt={scene?.title ?? ""}>
        {!pic && scene && <div className="frame-center">No picture for this scene yet</div>}
      </Frame>
      <span className="tl-still-note">{note}</span>
    </div>
  );
}

function SceneInfo({ scene, index, count, said }: { scene: TimelineScene | null; index: number; count: number; said: string[] }) {
  if (!scene) {
    return <aside className="tl-info"><p className="muted">{count ? "Before the first scene." : "This video has no scene list."}</p></aside>;
  }
  const shot = [scene.framing, scene.movement].filter(Boolean).join(" · ");
  return (
    <aside className="tl-info" aria-label="Scene">
      <small>Scene {index + 1} of {count}</small>
      <h3>{scene.title}</h3>
      <p className="tl-info-time">{clock(scene.start)}–{clock(scene.end)} · {secs(Math.round((scene.end - scene.start) * 10) / 10)}</p>
      {scene.description && scene.description !== scene.title && <p>{scene.description}</p>}
      {said.length > 0 && (
        <>
          <h4>Words</h4>
          {said.map((line, i) => <p key={i} className="tl-info-said">{line}</p>)}
        </>
      )}
      {shot && (
        <>
          <h4>Shot</h4>
          <p>{shot}</p>
        </>
      )}
    </aside>
  );
}

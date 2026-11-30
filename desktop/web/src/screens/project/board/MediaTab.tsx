// OWNER: agent "board" (see desktop/web/CONTRACT.md).
// Media: the renders first (player + list), then every picture and sound the production made.
import { useEffect, useState } from "react";
import type { TabProps } from "../ProjectScreen";
import { urls } from "../../../api/client";
import type { Asset, Board } from "../../../api/types";
import { Empty, Frame, Icon, ago, bytes, clock } from "../../../ui";
import { AudioRow, Facts, Pane, SectionHead, Sheet, assetFacts, fileName } from "./common";

interface Visual {
  path: string;
  video: boolean;
  scene: number | null; // 0-based scene index
  asset: Asset | null;
  inCut: boolean;
  snapshot?: boolean;
}
interface Sound {
  path: string;
  music: boolean;
  scene: number | null;
  asset: Asset | null;
}

const VIDEO = /\.(mp4|mov|webm|mkv|m4v)$/i;

function collect(board: Board) {
  const visuals: Visual[] = [];
  const sounds: Sound[] = [];
  const seenV = new Set<string>(), seenS = new Set<string>();
  (board.storyboard?.scenes ?? []).forEach((s, i) => {
    const all = [...(s.visual ? [s.visual] : []), ...s.takes];
    for (const a of all) {
      if (!a.exists || !a.renderable || seenV.has(a.path)) continue;
      seenV.add(a.path);
      visuals.push({ path: a.path, video: a.type === "video" || VIDEO.test(a.path), scene: i, asset: a, inCut: s.visual?.path === a.path });
    }
    for (const a of s.audio) {
      if (!a.exists || seenS.has(a.path)) continue;
      seenS.add(a.path);
      sounds.push({ path: a.path, music: a.type === "music", scene: i, asset: a });
    }
  });
  for (const m of board.media?.music ?? []) {
    if (seenS.has(m.path)) continue;
    seenS.add(m.path);
    sounds.push({ path: m.path, music: true, scene: null, asset: null });
  }
  for (const snap of board.media?.snapshots ?? []) {
    if (seenV.has(snap.path)) continue;
    seenV.add(snap.path);
    visuals.push({ path: snap.path, video: false, scene: null, asset: null, inCut: false, snapshot: true });
  }
  return { visuals, sounds };
}

export function MediaTab({ project, board }: TabProps) {
  const [pick, setPick] = useState(0);
  const [view, setView] = useState<number | null>(null);
  useEffect(() => {
    setPick(0);
    setView(null);
  }, [project]);
  if (!board) {
    return (
      <Pane>
        <Empty title="Nothing here yet">Renders and every generated picture and sound land here.</Empty>
      </Pane>
    );
  }
  const renders = board.media?.renders ?? [];
  const { visuals, sounds } = collect(board);
  if (!renders.length && !visuals.length && !sounds.length) {
    return (
      <Pane>
        <Empty title="Nothing here yet">Renders and every generated picture and sound land here.</Empty>
      </Pane>
    );
  }
  const current = renders[Math.min(pick, renders.length - 1)];
  const voices = sounds.filter((s) => !s.music);
  const music = sounds.filter((s) => s.music);
  const seen = view != null ? visuals[view] : null;

  return (
    <Pane>
      {current ? (
        <section className="board-sec">
          <div className="board-player">
            <video key={current.path} src={urls.media(project, current.path)} poster={urls.thumb(project, current.path, 1280)}
              controls playsInline preload="metadata" />
          </div>
          <div className="board-renders" role="listbox" aria-label="Renders">
            {renders.map((r, i) => (
              <button key={r.path} type="button" role="option" aria-selected={r === current}
                className={`board-render ${r === current ? "on" : ""}`} onClick={() => setPick(i)}>
                <Icon name={r === current ? "play" : "film"} size={14} />
                <span className="board-render-name">{fileName(r.path)}</span>
                {i === 0 && renders.length > 1 && <span className="board-chip ok">Latest</span>}
                <span className="board-render-meta">{bytes(r.size)} · {ago(r.mtime)}</span>
              </button>
            ))}
          </div>
        </section>
      ) : (
        <div className="board-note"><Icon name="film" size={15} />No render yet. The finished video plays here once the agent renders it.</div>
      )}

      {visuals.length > 0 && (
        <section className="board-sec">
          <SectionHead title="Pictures and clips" note={visuals.length} />
          <div className="board-grid">
            {visuals.map((v, i) => (
              <button key={v.path} type="button" className="board-tile" onClick={() => setView(i)}>
                <Frame src={urls.thumb(project, v.path, 480)} alt={fileName(v.path)}
                  tags={[
                    ...(v.scene != null ? [{ text: `Scene ${v.scene + 1}` }] : v.snapshot ? [{ text: "Snapshot" }] : []),
                    ...(v.video ? [{ text: <Icon name="play" size={10} />, at: "bottom" as const }] : []),
                  ]} />
                <span className="board-tile-cap">
                  <span className="board-tile-name">{fileName(v.path)}</span>
                  {v.inCut && <span className="board-chip ok">in the cut</span>}
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      {voices.length > 0 && (
        <section className="board-sec">
          <SectionHead title="Voice and sound" note={voices.length} />
          <div className="board-audios">
            {voices.map((s) => (
              <AudioRow key={s.path} project={project} path={s.path} name={fileName(s.path)} icon="mic"
                meta={[s.scene != null ? `Scene ${s.scene + 1}` : null, s.asset?.duration_seconds != null ? clock(s.asset.duration_seconds) : null,
                  s.asset?.source_tool || s.asset?.provider].filter(Boolean).join(" · ")} />
            ))}
          </div>
        </section>
      )}

      {music.length > 0 && (
        <section className="board-sec">
          <SectionHead title="Music" note={music.length} />
          <div className="board-audios">
            {music.map((s) => (
              <AudioRow key={s.path} project={project} path={s.path} name={fileName(s.path)} icon="music"
                meta={[s.asset?.duration_seconds != null ? clock(s.asset.duration_seconds) : null, s.asset?.source_tool || s.asset?.provider].filter(Boolean).join(" · ") || null} />
            ))}
          </div>
        </section>
      )}

      {seen && view != null && (
        <Sheet
          kicker={seen.scene != null ? `Scene ${seen.scene + 1}${seen.inCut ? " · in the cut" : ""}` : seen.snapshot ? "Snapshot" : "File"}
          title={fileName(seen.path)}
          onClose={() => setView(null)}
          onPrev={view > 0 ? () => setView(view - 1) : undefined}
          onNext={view < visuals.length - 1 ? () => setView(view + 1) : undefined}
        >
          {seen.video ? (
            <div className="frame board-bigframe">
              <video key={seen.path} src={urls.media(project, seen.path)} poster={urls.thumb(project, seen.path, 1280)} controls playsInline preload="metadata" />
            </div>
          ) : (
            <Frame src={urls.thumb(project, seen.path, 1280)} alt={fileName(seen.path)} className="board-bigframe" />
          )}
          {seen.asset?.prompt && (
            <section className="board-sheet-sec">
              <h4>Prompt</h4>
              <p className="board-prompt">{seen.asset.prompt}</p>
            </section>
          )}
          <section className="board-sheet-sec">
            <h4>Details</h4>
            <Facts items={[["File", <span className="board-wrap">{seen.path}</span>], ...(seen.asset ? assetFacts(seen.asset) : [])]} />
          </section>
        </Sheet>
      )}
    </Pane>
  );
}

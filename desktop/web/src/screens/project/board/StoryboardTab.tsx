// OWNER: agent "board" (see desktop/web/CONTRACT.md).
// Storyboard: one card per scene, filling in as the agent generates frames. A click opens the scene.
import { useEffect, useState } from "react";
import type { TabProps } from "../ProjectScreen";
import { urls } from "../../../api/client";
import type { Asset, SceneCard } from "../../../api/types";
import { Empty, Frame, Icon, Pill, clock } from "../../../ui";
import { AudioRow, Facts, Pane, Sheet, assetFacts, fileName, secs, span, str } from "./common";

const showable = (a: Asset | null | undefined): a is Asset => !!a && a.exists && a.renderable;

export function StoryboardTab({ project, board }: TabProps) {
  const [open, setOpen] = useState<number | null>(null);
  useEffect(() => setOpen(null), [project]);
  const scenes = board?.storyboard?.scenes ?? [];
  if (!scenes.length) {
    return (
      <Pane>
        <Empty title="No scenes yet">Scenes appear here, one card each, once the scene plan is ready.</Empty>
      </Pane>
    );
  }
  const total = board?.storyboard?.total_duration_seconds ?? scenes.reduce((n, s) => n + (s.duration_seconds || 0), 0);
  const ready = scenes.filter((s) => showable(s.visual)).length;
  const generating = scenes.filter((s) => s.generating).length;
  const waiting = scenes.filter((s) => !s.generating && !showable(s.visual)).length;

  return (
    <Pane>
      <div className="board-sum">
        <span className="board-sum-big serif">{clock(total)}</span>
        <span className="board-sum-text">
          {scenes.length} {scenes.length === 1 ? "scene" : "scenes"}
          <span className="board-sum-parts">
            <span><i className="board-key ok" />{ready} with a picture</span>
            {generating > 0 && <span><i className="board-key run" />{generating} generating</span>}
            {waiting > 0 && <span><i className="board-key" />{waiting} waiting</span>}
          </span>
        </span>
      </div>
      <div className="board-scenes">
        {scenes.map((s, i) => (
          <SceneTile key={s.id || i} project={project} scene={s} index={i} onOpen={() => setOpen(i)} />
        ))}
      </div>
      {open != null && scenes[open] && (
        <SceneSheet
          project={project}
          scene={scenes[open]}
          index={open}
          count={scenes.length}
          onClose={() => setOpen(null)}
          onPrev={open > 0 ? () => setOpen(open - 1) : undefined}
          onNext={open < scenes.length - 1 ? () => setOpen(open + 1) : undefined}
        />
      )}
    </Pane>
  );
}

function SceneFrame({ project, scene, index, big, asset }: { project: string; scene: SceneCard; index: number; big?: boolean; asset?: Asset | null }) {
  const a = asset !== undefined ? asset : scene.visual;
  const has = showable(a);
  const tags = big ? undefined : [
    { text: index + 1 },
    ...(scene.duration_seconds != null ? [{ text: secs(scene.duration_seconds), at: "bottom" as const }] : []),
  ];
  if (has && big && a.type === "video") {
    return (
      <div className="frame board-bigframe">
        <video src={urls.media(project, a.path)} poster={urls.thumb(project, a.path, 1280)} controls playsInline preload="metadata" />
      </div>
    );
  }
  return (
    <Frame src={has ? urls.thumb(project, a.path, big ? 1280 : 480) : null} alt={scene.description || `Scene ${index + 1}`}
      className={big ? "board-bigframe" : ""} tags={tags}>
      {!has && scene.generating && <div className="shimmer board-fill" />}
      {!has && <div className="frame-center">{scene.generating ? "Generating…" : "Waiting"}</div>}
      {has && scene.generating && !big && <span className="board-genbadge"><span className="spin" />New take</span>}
      {scene.hero_moment && !big && <span className="board-hero" title="Hero moment"><Icon name="sparkle" size={12} />Hero</span>}
    </Frame>
  );
}

function SceneTile({ project, scene, index, onOpen }: { project: string; scene: SceneCard; index: number; onOpen: () => void }) {
  const when = span(scene.start_seconds, scene.end_seconds);
  const title = str(scene.description) || `Scene ${index + 1}`;
  const meta = [str(scene.framing), str(scene.movement)].filter(Boolean).join(" · ");
  return (
    <button type="button" className={`board-scene ${scene.hero_moment ? "hero" : ""}`} onClick={onOpen}>
      <SceneFrame project={project} scene={scene} index={index} />
      <div className="board-scene-body">
        <div className="board-scene-kicker">
          {scene.section_label && <span>{scene.section_label}</span>}
          {when && <span className="board-tc">{when}</span>}
        </div>
        <b>{title}</b>
        {scene.narration ? <p className="board-line">“{scene.narration}”</p> : <p className="board-line none">No narration</p>}
        <div className="board-scene-foot">
          {meta && <span className="board-quiet">{meta}</span>}
          <span className="board-chips">
            {scene.takes.length > 1 && <span className="board-chip">{scene.takes.length} takes</span>}
            {scene.audio.length > 0 && <span className="board-chip ok"><Icon name="mic" size={11} />voice</span>}
          </span>
        </div>
      </div>
    </button>
  );
}

function SceneSheet({ project, scene, index, count, onClose, onPrev, onNext }: {
  project: string; scene: SceneCard; index: number; count: number; onClose: () => void; onPrev?: () => void; onNext?: () => void;
}) {
  const takes = scene.takes.length ? scene.takes : scene.visual ? [scene.visual] : [];
  const chosenIdx = Math.max(0, takes.findIndex((t) => scene.visual && t.path === scene.visual.path));
  const [pick, setPick] = useState(chosenIdx);
  useEffect(() => setPick(chosenIdx), [scene.id, chosenIdx]);
  const take = takes[pick] ?? null;
  const when = span(scene.start_seconds, scene.end_seconds);
  const shot = str(scene.shot_intent);

  return (
    <Sheet
      kicker={<>Scene {index + 1} of {count}{scene.section_label ? ` · ${scene.section_label}` : ""}{when ? ` · ${when}` : ""}</>}
      title={str(scene.description) || `Scene ${index + 1}`}
      onClose={onClose} onPrev={onPrev} onNext={onNext}
    >
      <SceneFrame project={project} scene={scene} index={index} big asset={take} />
      {scene.generating && (
        <div className="board-note run"><span className="spin" />Generating{scene.generating_tool ? <> with {scene.generating_tool}</> : null}…</div>
      )}

      {takes.length > 1 && (
        <div className="board-takes" role="listbox" aria-label="Takes">
          {takes.map((t, i) => (
            <button key={t.path + i} type="button" role="option" aria-selected={i === pick}
              className={`board-take ${i === pick ? "on" : ""}`} onClick={() => setPick(i)} title={fileName(t.path)}>
              <Frame src={showable(t) ? urls.thumb(project, t.path, 320) : null}>
                {!showable(t) && <div className="frame-center">Missing</div>}
              </Frame>
              <span>Take {i + 1}{i === chosenIdx && scene.visual ? " · in the cut" : ""}</span>
            </button>
          ))}
        </div>
      )}

      {scene.narration && (
        <section className="board-sheet-sec">
          <h4>Narration</h4>
          <blockquote className="board-quote">{scene.narration}</blockquote>
        </section>
      )}

      {take?.prompt && (
        <section className="board-sheet-sec">
          <h4>Prompt{takes.length > 1 ? ` · take ${pick + 1}` : ""}</h4>
          <p className="board-prompt">{take.prompt}</p>
        </section>
      )}

      <section className="board-sheet-sec">
        <h4>Shot</h4>
        <Facts items={[
          ["Length", scene.duration_seconds != null ? secs(scene.duration_seconds) : null],
          ["Framing", str(scene.framing)],
          ["Movement", str(scene.movement)],
          ["Intent", shot],
          ["Hero moment", scene.hero_moment ? <Pill tone="ember">Yes</Pill> : null],
        ]} />
      </section>

      {take && (
        <section className="board-sheet-sec">
          <h4>Picture</h4>
          <Facts items={[["File", <span className="board-wrap">{fileName(take.path)}</span>], ...assetFacts(take)]} />
        </section>
      )}

      {scene.audio.length > 0 && (
        <section className="board-sheet-sec">
          <h4>Sound</h4>
          <div className="board-audios">
            {scene.audio.map((a, i) => (
              <AudioRow key={a.path + i} project={project} path={a.path} name={fileName(a.path)}
                meta={[a.duration_seconds != null ? clock(a.duration_seconds) : null, a.source_tool || a.provider].filter(Boolean).join(" · ")} />
            ))}
          </div>
        </section>
      )}

      {!take && !scene.generating && (
        <p className="board-quiet">No picture yet. It appears here as soon as the agent makes it.</p>
      )}
    </Sheet>
  );
}

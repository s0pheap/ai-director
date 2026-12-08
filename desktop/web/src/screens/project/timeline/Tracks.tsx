// The tracks under the player: a ruler, the scenes, and the captions, voice, music and finished sound that exist.
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent, ReactNode } from "react";
import { api, urls } from "../../../api/client";
import type { CaptionTrack, Peaks, SoundClip, Timeline, TimelineScene } from "../../../api/types";
import { IconButton, clock } from "../../../ui";
import { fileName } from "../board/common";

const STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600];
const ZOOM = 1.5;
const MAX_PPS = 140; // closest zoom, in pixels per second

export function Tracks({ project, data, captions, now, current, playing, onSeek }: {
  project: string; data: Timeline; captions: CaptionTrack | null; now: number; current: number; playing: boolean; onSeek: (t: number) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  const [zoom, setZoom] = useState(1);
  const dragging = useRef(false);

  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const measure = () => setRoom(el.clientWidth);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const total = Math.max(data.duration, 0.1);
  const fit = room / total; // zoom 1: the whole video fits
  const pps = Math.max(fit, Math.min(fit * zoom, MAX_PPS));
  const width = Math.max(room, total * pps);

  // Zooming keeps the playhead in the middle; playing turns the page when it runs out of view.
  const x = now * pps;
  const latest = useRef(x);
  latest.current = x;
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = latest.current - el.clientWidth / 2;
  }, [pps]);
  useEffect(() => {
    const el = scroller.current;
    if (!el || dragging.current) return;
    if (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth) el.scrollLeft = playing ? x - 24 : x - el.clientWidth / 2;
  }, [x, playing]);

  const timeAt = (e: PointerEvent<HTMLElement>) => (e.clientX - e.currentTarget.getBoundingClientRect().left) / pps;
  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || (e.target as HTMLElement).closest("button")) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    dragging.current = true;
    onSeek(timeAt(e));
  };
  const release = () => (dragging.current = false);
  const sound = useMemo(
    () => (data.render ? [{ path: data.render.path, start: 0, end: data.render.duration ?? total, v: data.render.v }] : []),
    [data, total],
  );

  return (
    <section className="tl-tracks" aria-label="Tracks">
      <div className="tl-labels">
        <div className="tl-zoom">
          <IconButton icon="minus" size="sm" label="Zoom out" disabled={zoom <= 1} onClick={() => setZoom((z) => Math.max(1, z / ZOOM))} />
          <IconButton icon="plus" size="sm" label="Zoom in" disabled={pps >= MAX_PPS} onClick={() => setZoom((z) => z * ZOOM)} />
        </div>
        {data.scenes.length > 0 && <span className="tl-label scenes">Scenes</span>}
        {captions && <span className="tl-label captions">Captions</span>}
        {data.voice.length > 0 && <span className="tl-label">Voice</span>}
        {data.music.length > 0 && <span className="tl-label">Music</span>}
        {sound.length > 0 && <span className="tl-label">Full sound</span>}
      </div>
      <div className="tl-scroll" ref={scroller}>
        <div className="tl-inner" style={{ width }} onPointerDown={down}
          onPointerMove={(e) => dragging.current && onSeek(timeAt(e))} onPointerUp={release} onPointerCancel={release}>
          {room > 0 && (
            <>
              <div className="tl-ruler" role="slider" tabIndex={0} aria-label="Position" aria-valuemin={0} aria-valuemax={Math.round(total)}
                aria-valuenow={Math.round(now)} aria-valuetext={clock(now)}>
                <Ticks total={total} pps={pps} width={width} />
              </div>
              <Scenes project={project} data={data} pps={pps} current={current} onSeek={onSeek} />
              {captions && <Captions track={captions} pps={pps} onSeek={onSeek} />}
              <Waves project={project} clips={data.voice} pps={pps} tone="voice" />
              <Waves project={project} clips={data.music} pps={pps} tone="music" />
              <Waves project={project} clips={sound} pps={pps} tone="sound" />
              <div className="tl-head" style={{ transform: `translateX(${x}px)` }} />
            </>
          )}
        </div>
      </div>
    </section>
  );
}

const Row = ({ children, className = "" }: { children: ReactNode; className?: string }) => <div className={`tl-row ${className}`}>{children}</div>;

const Ticks = memo(function Ticks({ total, pps, width }: { total: number; pps: number; width: number }) {
  const step = STEPS.find((s) => s * pps >= 56) ?? Math.ceil(56 / pps / 600) * 600;
  return (
    <>
      {Array.from({ length: Math.floor(total / step) + 1 }, (_, i) => i * step).filter((t) => t * pps <= width - 34)
        .map((t) => <span key={t} style={{ left: t * pps }}>{clock(t)}</span>)}
    </>
  );
});

/** The real picture from the video when the times are right, else the scene's own. */
export const scenePicture = (project: string, { render, matches }: Timeline, s: TimelineScene) =>
  render && matches ? urls.version(urls.frame(project, render.path, (s.start + s.end) / 2), render.v)
    : s.visual ? urls.thumb(project, s.visual, 320) : null;

const Scenes = memo(function Scenes({ project, data, pps, current, onSeek }: {
  project: string; data: Timeline; pps: number; current: number; onSeek: (t: number) => void;
}) {
  const { render, matches, scenes } = data;
  if (!scenes.length) return null;
  return (
    <Row className="scenes">
      {scenes.map((s, i) => {
        const w = (s.end - s.start) * pps;
        const pic = scenePicture(project, data, s);
        return (
          <button key={`${s.id}-${i}`} type="button" className={["tl-scene", i === current && "on", render && !matches && "guess"].filter(Boolean).join(" ")}
            style={{ left: s.start * pps, width: Math.max(3, w - 2) }} onClick={() => onSeek(s.start)}
            aria-label={`Scene ${i + 1}: ${s.title}, starts at ${clock(s.start)}`} aria-current={i === current || undefined}
            title={`${i + 1}. ${s.title} · ${clock(s.start)}–${clock(s.end)}`}>
            {pic && <img key={pic} src={pic} alt="" loading="lazy" draggable={false} onError={(e) => (e.currentTarget.style.display = "none")} />}
            {w > 22 && <span><b>{i + 1}</b>{w > 74 && ` ${s.title}`}</span>}
          </button>
        );
      })}
    </Row>
  );
});

const Captions = memo(function Captions({ track, pps, onSeek }: { track: CaptionTrack; pps: number; onSeek: (t: number) => void }) {
  return (
    <Row className="captions">
      {track.items.map((c, i) => (
        <button key={i} type="button" tabIndex={-1} className="tl-cap" style={{ left: c.start * pps, width: Math.max(2, (c.end - c.start) * pps - 1) }}
          onClick={() => onSeek(c.start)} title={c.text}>{c.text}</button>
      ))}
    </Row>
  );
});

const Waves = memo(function Waves({ project, clips, pps, tone }: { project: string; clips: SoundClip[]; pps: number; tone: "voice" | "music" | "sound" }) {
  if (!clips.length) return null;
  return <Row>{clips.map((c) => <Wave key={`${c.path}-${c.start}`} project={project} clip={c} pps={pps} tone={tone} />)}</Row>;
});

// One request per file and version, shared by every clip and kept while the app is open.
const asked = new Map<string, Promise<Peaks>>();
function peaksOf(project: string, path: string, v: number): Promise<Peaks> {
  const key = `${project}|${path}|${v}`;
  let p = asked.get(key);
  if (!p) {
    p = api.peaks(project, path);
    p.catch(() => asked.delete(key));
    asked.set(key, p);
  }
  return p;
}

function Wave({ project, clip, pps, tone }: { project: string; clip: SoundClip; pps: number; tone: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [wave, setWave] = useState<Peaks | null>(null);
  const [failed, setFailed] = useState(false);
  const { path, v, start, end } = clip;
  useEffect(() => {
    let alive = true;
    setFailed(false);
    peaksOf(project, path, v).then((p) => alive && setWave(p)).catch(() => alive && setFailed(true));
    return () => void (alive = false);
  }, [project, path, v]);
  const loudest = useMemo(() => (wave?.peaks ?? []).reduce((m, p) => Math.max(m, p), 8), [wave]);
  const width = Math.max(2, (end - start) * pps);

  useEffect(() => {
    const el = canvas.current;
    const g = el?.getContext("2d");
    if (!el || !g || !wave?.peaks.length) return;
    const ratio = window.devicePixelRatio || 1;
    const w = (el.width = Math.min(8192, Math.round(width * ratio))); // wider ones are stretched by the page
    const h = (el.height = Math.round(el.clientHeight * ratio));
    g.fillStyle = getComputedStyle(el).color;
    const perPixel = ((end - start) * wave.per_second) / w;
    for (let px = 0; px < w; px++) {
      const from = Math.floor(px * perPixel);
      const to = Math.max(from + 1, Math.floor((px + 1) * perPixel));
      let top = 0;
      for (let i = from; i < to; i++) top = Math.max(top, wave.peaks[i] ?? 0);
      const tall = Math.max(ratio, (top / loudest) * (h - 4 * ratio));
      g.fillRect(px, (h - tall) / 2, 1, tall);
    }
  }, [wave, width, loudest, start, end]);

  return (
    <div className={`tl-wave ${tone}`} style={{ left: start * pps, width }}
      title={tone === "sound" ? "Everything you hear in the finished video" : fileName(path)}>
      {failed ? <span>Couldn't read this sound</span> : wave && !wave.peaks.length ? <span>No sound</span> : <canvas ref={canvas} />}
    </div>
  );
}

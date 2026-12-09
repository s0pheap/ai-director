// How loud the voice, the music and the rest are. The server takes the video's sound apart into layers
// (desktop/sound.py); they play here in place of the video's own sound, so a slider is heard at once.
// Saving makes a new video next to the old one, without the agent.
import { useEffect, useRef, useState } from "react";
import type { RefObject } from "react";
import { api, errorText, urls } from "../../../api/client";
import type { SoundLayer, SoundLayers } from "../../../api/types";
import { useApp } from "../../../app/store";
import { Button, IconButton, Segmented, Spinner } from "../../../ui";
import { fileName } from "../board/common";

type Levels = Partial<Record<SoundLayer, number>>;

/** Like gains() in desktop/sound.py: what got louder makes the rest quieter, not the video louder than it was. */
function gains(sound: SoundLayers, levels: Levels): number[] {
  const g = sound.layers.map((n) => 10 ** ((levels[n] ?? 0) / 20));
  const power = g.reduce((sum, a, i) => sum + g.reduce((s, b, j) => s + a * b * sound.table[i][j], 0), 0);
  const all = power > 0 ? Math.min(1, 1 / Math.sqrt(power)) : 1;
  return g.map((x) => x * all);
}

function nameOf(layer: SoundLayer, sound: SoundLayers): string {
  if (layer !== "other") return layer === "voice" ? "Voice" : "Music";
  if (!sound.layers.includes("music")) return "Music and other sounds";
  return sound.layers.includes("voice") ? "Other sounds" : "Everything else";
}

/** Play the layers with `levels` in time with the video, which is silent meanwhile. */
function useLayers(project: string, sound: SoundLayers | null, video: RefObject<HTMLVideoElement | null>, levels: Levels, onError: () => void) {
  const set = useRef<((to: number[]) => void) | null>(null);
  const failed = useRef(onError);
  failed.current = onError;
  const wanted = sound ? gains(sound, levels) : [];
  const latest = useRef(wanted);
  latest.current = wanted;

  useEffect(() => {
    const v = video.current;
    if (!sound || sound.audible.length < 2 || !v) return;
    const ctx = new AudioContext();
    const audio = new Audio(urls.soundLayers(project, sound.key));
    audio.preload = "auto";
    audio.preservesPitch = false; // no stretching: it would blur the sound
    const source = ctx.createMediaElementSource(audio);
    const split = ctx.createChannelSplitter(2 * sound.layers.length);
    const join = ctx.createChannelMerger(2);
    source.connect(split);
    const knobs = sound.layers.map((_, i) => [0, 1].map((side) => {
      const knob = ctx.createGain();
      knob.gain.value = latest.current[i] / sound.scale;
      split.connect(knob, 2 * i + side);
      knob.connect(join, 0, side);
      return knob.gain;
    }));
    join.connect(ctx.destination);
    set.current = (to) => knobs.forEach((pair, i) => pair.forEach((k) => k.setTargetAtTime(to[i] / sound.scale, ctx.currentTime, 0.015)));

    const follow = () => {
      if (v.paused || v.ended || v.seeking || v.readyState < 3) return audio.pause();
      const to = v.currentTime + ctx.baseLatency + (ctx.outputLatency || 0);
      if (to >= (audio.duration || Infinity)) return audio.pause(); // the sound ends before the picture
      const late = to - audio.currentTime;
      if (Math.abs(late) > 0.15) audio.currentTime = to;
      // a little behind or ahead: catch up by playing at most 2% faster or slower, which nobody hears
      audio.playbackRate = v.playbackRate * (Math.abs(late) > 0.15 || Math.abs(late) < 0.01 ? 1 : 1 + Math.max(-0.02, Math.min(0.02, late)));
      if (ctx.state === "suspended") void ctx.resume();
      if (audio.paused) audio.play().catch(() => {}); // a pause right after
    };
    const bad = () => failed.current();
    const on = ["play", "playing", "pause", "waiting", "seeking", "seeked", "ended", "timeupdate", "ratechange"];
    on.forEach((name) => v.addEventListener(name, follow));
    audio.addEventListener("canplay", follow);
    audio.addEventListener("error", bad);
    v.muted = true;
    follow();
    return () => {
      on.forEach((name) => v.removeEventListener(name, follow));
      audio.removeEventListener("error", bad);
      audio.pause();
      audio.removeAttribute("src");
      audio.load();
      set.current = null;
      void ctx.close();
      v.muted = false;
    };
  }, [project, sound, video]);

  const now = wanted.join();
  useEffect(() => set.current?.(latest.current), [now]);
}

export function VolumePanel({ project, render, video, playable, onSaved, onClose }: {
  project: string; render: string; video: RefObject<HTMLVideoElement | null>; playable: boolean;
  onSaved: (path: string) => void; onClose: () => void;
}) {
  const { projects, go } = useApp();
  const busy = !!projects.find((p) => p.id === project)?.busy;
  const [sound, setSound] = useState<SoundLayers | null>(null);
  const [levels, setLevels] = useState<Levels>({});
  const [hear, setHear] = useState<"new" | "old">("new");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api.openSound(project, render)
      .then((s) => {
        if (!alive) return;
        setSound(s);
        setLevels(s.levels);
      })
      .catch((e) => alive && setError(errorText(e)));
    return () => void (alive = false);
  }, [project, render]);
  useLayers(project, sound, video, hear === "new" ? levels : {}, () => setError("The sound can't be played. Close the volume and open it again."));

  const top = (
    <div className="tl-form-top">
      <small>Volume</small>
      <span><IconButton icon="x" size="sm" label="Close the volume" onClick={onClose} /></span>
    </div>
  );
  if (!sound) {
    return (
      <aside className="tl-info tl-form" aria-label="Volume">
        {top}
        {error ? <p className="field-error" role="alert">{error}</p> : (
          <p className="tl-vol-wait"><Spinner /> Listening for the voice and the music. The first time can take a minute.</p>
        )}
      </aside>
    );
  }
  if (sound.audible.length < 2) {
    return (
      <aside className="tl-info tl-form" aria-label="Volume">
        {top}
        <p>The voice and the music of this video can't be told apart: the project has no separate sounds that match it.</p>
        <p>The agent can still change the volume. Tell it what should be louder or quieter.</p>
        <p><Button size="sm" onClick={() => go({ view: "project", project, tab: "studio" })}>Go to Studio</Button></p>
      </aside>
    );
  }

  const changed = sound.audible.some((n) => levels[n]); // from the original
  const different = sound.audible.some((n) => (levels[n] ?? 0) !== (sound.levels[n] ?? 0)); // from the video shown
  const save = () => {
    setSaving(true);
    setError(null);
    api.saveSound(project, render, sound.key, levels)
      .then((r) => onSaved(r.path))
      .catch((e) => {
        setError(errorText(e));
        setSaving(false);
      });
  };
  return (
    <aside className="tl-info tl-form" aria-label="Volume">
      {top}
      {sound.audible.map((n) => {
        const value = levels[n] ?? 0;
        const said = value ? `${value > 0 ? "+" : "−"}${Math.abs(value)} dB` : "Same";
        return (
          <label key={n} className="tl-vol">
            <span>{nameOf(n, sound)}<output>{said}</output></span>
            <input type="range" min={sound.min} max={sound.max} step={1} value={value} aria-valuetext={said} disabled={saving}
              onChange={(e) => {
                setLevels({ ...levels, [n]: Number(e.target.value) });
                setHear("new");
              }} />
          </label>
        );
      })}
      <p className="tl-vol-ends" aria-hidden="true"><span>Quieter</span><span>Louder</span></p>
      {playable ? (
        <div className="tl-vol-hear">
          <span>Hear</span>
          <Segmented value={hear} onChange={setHear} options={[{ id: "new", label: "New" }, { id: "old", label: "Original" }]} />
        </div>
      ) : <p className="muted">This video can't be played here, but you can still save it with other volumes.</p>}
      <div className="tl-vol-go">
        <Button size="sm" variant="primary" busy={saving} disabled={!changed || !different || busy} onClick={save}>Save as a new video</Button>
        <Button size="sm" variant="ghost" disabled={!changed || saving} onClick={() => setLevels({})}>Reset</Button>
      </div>
      {error && <p className="field-error" role="alert">{error}</p>}
      <p className="muted">
        {busy ? "The agent is working on this project. You can save when it is done."
          : `${fileName(sound.from)} stays as it is. The picture is not changed.`}
      </p>
    </aside>
  );
}

// The scene changes of one project: what the server keeps, and what is typed here and not saved yet.
// Every change is saved by itself a moment later, and at once when the tab closes or another video is shown.
import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText } from "../../../api/client";
import type { DraftScene, SceneDraft, Timeline } from "../../../api/types";

const SAVE_AFTER_MS = 500;

/** A draft entry with a name that stays the same while it moves around. */
export type Item = DraftScene & { key: string };
type Waiting = { project: string; render: string | null; ids: string[]; items: Item[] };

let made = 0;
export const newItem = (): Item => ({ key: `new${++made}`, from: null });
const keyed = (scenes: DraftScene[]): Item[] => scenes.map((s) => ({ ...s, key: s.from == null ? `new${++made}` : `s${s.from}` }));
const idsOf = (data: Timeline) => data.scenes.map((s) => s.id);

export function useSceneDraft(project: string, data: Timeline | null) {
  const [draft, setDraft] = useState<SceneDraft | null>(null); // as the server has it
  const [items, setItems] = useState<Item[]>([]); // the list being edited
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const waiting = useRef<Waiting | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const line = useRef<Promise<unknown>>(Promise.resolve()); // one save at a time, in order
  const mine = useRef<string | null>(null); // the scenes the typed text belongs to; the server's copy must not replace it
  const alive = useRef(true);

  /** Save what is waiting. Resolves with the draft as the server has it now; fails when it can't be saved. */
  const flush = useCallback((): Promise<SceneDraft | null | undefined> => {
    window.clearTimeout(timer.current);
    const run = line.current.catch(() => {}).then(async () => {
      const w = waiting.current;
      if (!w) return undefined;
      waiting.current = null;
      if (alive.current) setSaving(true);
      try {
        const { draft: kept } = await api.saveSceneDraft(w.project, w.render, w.ids, w.items);
        if (alive.current) {
          setDraft(kept);
          setError(null);
        }
        return kept;
      } catch (e) {
        waiting.current ??= w; // try again with the next change
        if (alive.current) setError(errorText(e));
        throw e;
      } finally {
        if (alive.current) setSaving(false);
      }
    });
    line.current = run;
    return run;
  }, []);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      flush().catch(() => {});
    };
  }, [flush]);

  const render = data?.render?.path ?? null;
  const read = useCallback(async () => {
    if (!data) return;
    const scenes = `${render}|${JSON.stringify(idsOf(data))}`;
    if (waiting.current && mine.current !== scenes) await flush().catch(() => {}); // changes made on the video shown before
    const { draft: kept } = await api.sceneDraft(project, render);
    if (!alive.current) return;
    setDraft(kept);
    if (mine.current === scenes) return;
    mine.current = null;
    waiting.current = null;
    setError(null);
    setItems(keyed(kept?.state === "here" ? kept.scenes : data.scenes.map((_, from) => ({ from }))));
  }, [project, data, render, flush]);
  useEffect(() => {
    read().catch(() => {});
  }, [read]);

  const change = useCallback((next: Item[]) => {
    if (!data) return;
    const ids = idsOf(data);
    mine.current = `${render}|${JSON.stringify(ids)}`;
    setItems(next);
    waiting.current = { project, render, ids, items: next };
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => flush().catch(() => {}), SAVE_AFTER_MS);
  }, [project, data, render, flush]);

  /** Forget every change (also after sending). */
  const reset = useCallback(() => {
    window.clearTimeout(timer.current);
    waiting.current = null;
    mine.current = null;
    setDraft(null);
    setError(null);
    setItems(keyed((data?.scenes ?? []).map((_, from) => ({ from }))));
  }, [data]);
  const clear = useCallback(async () => {
    window.clearTimeout(timer.current);
    waiting.current = null;
    await line.current.catch(() => {});
    await api.clearSceneDraft(project);
    reset();
  }, [project, reset]);

  return { draft, items, change, flush, clear, reset, saving, error };
}

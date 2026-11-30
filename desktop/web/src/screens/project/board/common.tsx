// OWNER: agent "board". Small pieces shared by the Storyboard, Script, Media and Cost tabs.
import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import { urls } from "../../../api/client";
import type { Asset } from "../../../api/types";
import { Icon, IconButton, clock, money } from "../../../ui";
import type { IconName } from "../../../ui";
import "./board.css";

/** The scrolling body of a board tab. */
export function Pane({ children, narrow }: { children: ReactNode; narrow?: boolean }) {
  return (
    <div className="board-pane">
      <div className={narrow ? "board-inner narrow" : "board-inner"}>{children}</div>
    </div>
  );
}

export function SectionHead({ title, note, children }: { title: string; note?: ReactNode; children?: ReactNode }) {
  return (
    <div className="board-head">
      <h3>{title}</h3>
      {note != null && <span className="board-head-note">{note}</span>}
      {children && <div className="board-head-side">{children}</div>}
    </div>
  );
}

/** A side sheet (wide detail view). Escape closes; left/right call onPrev/onNext. */
export function Sheet({ title, kicker, onClose, onPrev, onNext, children }: {
  title: ReactNode; kicker?: ReactNode; onClose: () => void; onPrev?: () => void; onNext?: () => void; children: ReactNode;
}) {
  const sheetRef = useRef<HTMLElement>(null);
  useEffect(() => {
    sheetRef.current?.focus();
  }, []);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (e.key === "Escape") onClose();
      else if (tag === "AUDIO" || tag === "VIDEO" || tag === "INPUT") return;
      else if (e.key === "ArrowLeft" && onPrev) onPrev();
      else if (e.key === "ArrowRight" && onNext) onNext();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose, onPrev, onNext]);
  return (
    <div className="board-sheet-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside ref={sheetRef} tabIndex={-1} className="board-sheet" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Details"}>
        <header className="board-sheet-top">
          <div className="board-sheet-title">
            {kicker && <small>{kicker}</small>}
            <h2>{title}</h2>
          </div>
          {(onPrev || onNext) && (
            <>
              <IconButton icon="back" label="Previous" size="sm" onClick={onPrev} disabled={!onPrev} />
              <IconButton icon="next" label="Next" size="sm" onClick={onNext} disabled={!onNext} />
            </>
          )}
          <IconButton icon="x" label="Close" onClick={onClose} />
        </header>
        <div className="board-sheet-body">{children}</div>
      </aside>
    </div>
  );
}

/** Key/value facts in a quiet two-column list. Empty values are skipped. */
export function Facts({ items }: { items: [string, ReactNode][] }) {
  const shown = items.filter(([, v]) => v !== null && v !== undefined && v !== "" && v !== false);
  if (!shown.length) return null;
  return (
    <dl className="board-facts">
      {shown.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Facts about one generated file. */
export function assetFacts(a: Asset): [string, ReactNode][] {
  return [
    ["Provider", a.provider],
    ["Model", a.model],
    ["Tool", a.source_tool],
    ["Cost", a.cost_usd != null ? money(a.cost_usd, a.cost_usd > 0 && a.cost_usd < 0.01 ? 3 : 2) : null],
    ["Size", a.resolution],
    ["Length", a.duration_seconds != null ? clock(a.duration_seconds) : null],
    ["Quality", a.quality_score != null ? `${Math.round(a.quality_score * (a.quality_score <= 1 ? 100 : 1))} / 100` : null],
  ];
}

/** A compact audio row: icon, name, meta and a native player that loads on demand. */
export function AudioRow({ project, path, name, meta, icon = "mic" }: {
  project: string; path: string; name: ReactNode; meta?: ReactNode; icon?: IconName;
}) {
  return (
    <div className="board-audio">
      <span className="board-audio-icon"><Icon name={icon} size={15} /></span>
      <div className="board-audio-text">
        <b>{name}</b>
        {meta && <small>{meta}</small>}
      </div>
      <audio controls preload="none" src={urls.media(project, path)} />
    </div>
  );
}

// ---------------------------------------------------------------- loose-JSON helpers
/** A trimmed string, or null. Numbers are turned into text. */
export function str(v: unknown): string | null {
  if (typeof v === "string") return v.trim() || null;
  if (typeof v === "number" && Number.isFinite(v)) return String(v);
  return null;
}
export function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}
export function obj(v: unknown): Record<string, unknown> | null {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}
export function list(v: unknown): unknown[] {
  return Array.isArray(v) ? v : [];
}
export const fileName = (path: string) => path.split("/").pop() || path;
export function span(start: number | null | undefined, end: number | null | undefined): string | null {
  if (start == null) return null;
  return end != null ? `${clock(start)}–${clock(end)}` : clock(start);
}
/** "4.5 s" / "12 s" */
export const secs = (s: number | null | undefined) => (s == null ? null : `${Number.isInteger(s) ? s : s.toFixed(1)} s`);

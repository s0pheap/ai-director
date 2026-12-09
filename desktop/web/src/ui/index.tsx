// Shared building blocks. Screens compose these; they do not restyle them.
// Styles: src/styles/base.css (section "ui: ...").

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

// ---------------------------------------------------------------- Icon
const PATHS: Record<string, string> = {
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  expand: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  prev: "M18 6l-9 6 9 6zM6 5v14",
  skip: "M6 6l9 6-9 6zM18 5v14",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4.3-4.3",
  send: "M12 19V5M6 11l6-6 6 6",
  stop: "M7 7h10v10H7z",
  play: "M8 5v14l11-7z",
  pause: "M7 5h3v14H7zM14 5h3v14h-3z",
  check: "M5 12l4 4 10-10",
  x: "M6 6l12 12M18 6L6 18",
  menu: "M4 7h16M4 12h16M4 17h16",
  back: "M15 6l-6 6 6 6",
  next: "M9 6l6 6-6 6",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2",
  setup: "M9 11l3 3 8-8M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11",
  library: "M4 19V5M9 19V5M14 19l-3-14M18 19l2-14",
  film: "M4 5h16v14H4zM8 5v14M16 5v14M4 9h4M4 15h4M16 9h4M16 15h4",
  image: "M4 5h16v14H4zM8 10a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM20 15l-5-5-9 9",
  mic: "M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zM6 11a6 6 0 0 0 12 0M12 17v4",
  music: "M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
  volume: "M4 9v6h4l5 4V5L8 9zM16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12",
  upload: "M12 16V4M7 9l5-5 5 5M4 20h16",
  link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  download: "M12 4v12M7 11l5 5 5-5M4 20h16",
  refresh: "M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6",
  key: "M15 7a4 4 0 1 1-3.9 5H8v3H5v-3H3",
  bell: "M6 16v-5a6 6 0 0 1 12 0v5l2 2H4zM10 21h4",
  question: "M9.1 9a3 3 0 0 1 5.8 1c0 2-3 2.5-3 4.5M12 18h.01",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
  coin: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v10M15 9.5c0-1-1.3-2-3-2s-3 .8-3 2 1.3 1.8 3 2.2 3 1 3 2.3-1.3 2-3 2-3-1-3-2",
  sparkle: "M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
  external: "M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
  dots: "M5 12h.01M12 12h.01M19 12h.01",
  clip: "M20 11.5l-8.2 8.2a5 5 0 0 1-7.1-7.1l8.6-8.6a3.4 3.4 0 0 1 4.8 4.8l-8.6 8.6a1.8 1.8 0 0 1-2.5-2.5l7.9-7.9",
};
export type IconName = keyof typeof PATHS;
export function Icon({ name, size = 16, className = "" }: { name: IconName; size?: number; className?: string }) {
  const filled = name === "play" || name === "pause" || name === "stop";
  return (
    <svg className={`icon ${className}`} viewBox="0 0 24 24" width={size} height={size} aria-hidden="true"
      style={filled ? { fill: "currentColor", stroke: "none" } : undefined}>
      <path d={PATHS[name]} />
    </svg>
  );
}
export function Logo({ size = 22 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      {/* the app icon (desktop/assets/icon.png): ember tile, clapperboard, play mark */}
      <rect x="1" y="1" width="22" height="22" rx="5.5" fill="var(--ember)" />
      <path d="M5.5 7.3l12.6-2.6.45 2.2L5.95 9.5z" fill="#fff" />
      <path d="M8 6.8l1.6-.33-1 2.3-1.6.33zM11.2 6.15l1.6-.33-1 2.3-1.6.33zM14.4 5.5l1.6-.33-1 2.3-1.6.33z" fill="#22120a" />
      <rect x="5.4" y="10.1" width="13.2" height="8.6" rx="1.3" fill="#fff" />
      <path d="M10.4 12.1v4.6l4-2.3z" fill="var(--ember)" />
    </svg>
  );
}

// ---------------------------------------------------------------- Button
type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "default" | "primary" | "accent" | "ghost" | "danger";
  size?: "sm" | "md" | "lg";
  icon?: IconName;
  busy?: boolean;
  block?: boolean;
};
export function Button({ variant = "default", size = "md", icon, busy, block, className = "", children, disabled, ...rest }: BtnProps) {
  const cls = ["btn", variant !== "default" && variant, size !== "md" && size, block && "block", className].filter(Boolean).join(" ");
  return (
    <button type="button" className={cls} disabled={disabled || busy} {...rest}>
      {busy ? <span className="spin" /> : icon ? <Icon name={icon} size={size === "sm" ? 13 : 15} /> : null}
      {children}
    </button>
  );
}
export function IconButton({ icon, label, size = "md", solid, className = "", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & {
  icon: IconName; label: string; size?: "sm" | "md"; solid?: boolean;
}) {
  return (
    <button type="button" className={["ibtn", size === "sm" && "sm", solid && "solid", className].filter(Boolean).join(" ")}
      aria-label={label} title={label} {...rest}>
      <Icon name={icon} size={size === "sm" ? 14 : 17} />
    </button>
  );
}

// ---------------------------------------------------------------- small pieces
export const Pill = ({ tone, size, children }: { tone?: "ok" | "ember" | "bad"; size?: "lg"; children: ReactNode }) => (
  <span className={["pill", tone, size].filter(Boolean).join(" ")}>{children}</span>
);
export const Badge = ({ n }: { n: number }) => (n > 0 ? <span className="badge">{n}</span> : null);
export const Dot = ({ tone }: { tone?: "run" | "wait" | "bad" | null }) => <span className={`dot ${tone || ""}`} />;
export const Spinner = () => <span className="spin" role="status" aria-label="Loading" />;
export function Progress({ value }: { value?: number | null }) {
  const known = typeof value === "number";
  return (
    <div className={`progress ${known ? "" : "indeterminate"}`} role="progressbar" aria-valuenow={known ? Math.round(value * 100) : undefined}>
      <b style={known ? { width: `${Math.max(2, Math.min(100, value * 100))}%` } : undefined} />
    </div>
  );
}
export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <b>{title}</b>
      {children}
      {action && <div>{action}</div>}
    </div>
  );
}

/** A 16:9 (or 9:16) media box. Pass an image/video URL, or children for a custom state. */
export function Frame({ src, video, alt = "", vertical, tags, children, className = "" }: {
  src?: string | null; video?: boolean; alt?: string; vertical?: boolean; className?: string;
  tags?: { text: ReactNode; at?: "left" | "right" | "bottom"; yt?: boolean }[]; children?: ReactNode;
}) {
  return (
    <div className={`frame ${vertical ? "vertical" : ""} ${className}`}>
      {src && (video ? <video src={src} muted playsInline preload="metadata" /> : <img src={src} alt={alt} loading="lazy" />)}
      {children}
      {tags?.map((t, i) => (
        <span key={i} className={["frame-tag", t.at === "right" && "right", t.at === "bottom" && "bottom", t.yt && "yt"].filter(Boolean).join(" ")}>{t.text}</span>
      ))}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange, className = "" }: {
  tabs: { id: T; label: ReactNode; badge?: number }[]; value: T; onChange: (id: T) => void; className?: string;
}) {
  return (
    <div className={`tabs ${className}`} role="tablist">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={t.id === value} className={`tab ${t.id === value ? "on" : ""}`} onClick={() => onChange(t.id)}>
          {t.label}
          {t.badge ? <Badge n={t.badge} /> : null}
        </button>
      ))}
    </div>
  );
}
export function Segmented<T extends string>({ options, value, onChange }: {
  options: { id: T; label: ReactNode }[]; value: T; onChange: (id: T) => void;
}) {
  return (
    <div className="seg" role="radiogroup">
      {options.map((o) => (
        <button key={o.id} role="radio" aria-checked={o.id === value} className={o.id === value ? "on" : ""} onClick={() => onChange(o.id)}>{o.label}</button>
      ))}
    </div>
  );
}
export function Field({ label, help, error, htmlFor, children }: { label: ReactNode; help?: ReactNode; error?: string | null; htmlFor?: string; children: ReactNode }) {
  return (
    <div className="field">
      <label className="field-label" htmlFor={htmlFor}>
        {label}
        {help && <span className="field-help">{help}</span>}
      </label>
      {children}
      {error && <div className="field-error">{error}</div>}
    </div>
  );
}

// ---------------------------------------------------------------- Modal
export function Modal({ title, onClose, children, actions, wide }: { title: string; onClose: () => void; children: ReactNode; actions?: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <h2>{title}</h2>
        {children}
        {actions && <div className="modal-actions">{actions}</div>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- toasts: const toast = useToast(); toast("Saved") / toast(err, "bad")
type ToastItem = { id: number; text: string; tone?: "bad" };
const ToastCtx = createContext<(text: string, tone?: "bad") => void>(() => {});
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const seq = useRef(0);
  const push = useCallback((text: string, tone?: "bad") => {
    const id = ++seq.current;
    setItems((xs) => [...xs.slice(-3), { id, text, tone }]);
    window.setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), tone === "bad" ? 7000 : 3500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" aria-live="polite">
        {items.map((t) => <div key={t.id} className={`toast ${t.tone || ""}`}>{t.text}</div>)}
      </div>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

// ---------------------------------------------------------------- formatting
export const money = (usd: number | null | undefined, digits = 2) => (usd == null ? "–" : `$${usd.toFixed(digits)}`);
export function ago(unixSeconds: number | null | undefined): string {
  if (!unixSeconds) return "never";
  const s = Date.now() / 1000 - unixSeconds;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 2 * 86400) return "yesterday";
  return `${Math.floor(s / 86400)} days ago`;
}
export const clock = (seconds: number | null | undefined) =>
  seconds == null ? "–" : `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
export const bytes = (n: number | null | undefined) =>
  n == null ? "–" : n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`;
/** "scene_plan" -> "Scene plan" */
export const label = (id: string) => (id ? id.charAt(0).toUpperCase() + id.slice(1).replace(/[_-]+/g, " ") : id);

// ---------------------------------------------------------------- theme (Settings > App sets it; main.tsx applies it at start)
export type Theme = "dark" | "light" | "system";
export function getTheme(): Theme {
  try {
    const t = localStorage.getItem("om-theme");
    return t === "light" || t === "system" ? t : "dark";
  } catch {
    return "dark";
  }
}
export function setTheme(theme: Theme): void {
  try {
    localStorage.setItem("om-theme", theme);
  } catch {
    /* private mode: this session only */
  }
  const light = theme === "light" || (theme === "system" && window.matchMedia("(prefers-color-scheme: light)").matches);
  document.documentElement.dataset.theme = light ? "light" : "dark";
}

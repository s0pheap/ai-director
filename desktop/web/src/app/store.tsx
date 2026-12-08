// App-wide state: where we are (hash route), the project list, sign-in, setup readiness, and the
// draft a new production carries from Home to Pick a look.
//
//   const { route, go, projects, refreshProjects, status, ready, draft, setDraft } = useApp();
//
// Routes (location.hash):
//   #/                      home: the prompt
//   #/look                  pick a look for the draft (Home sends you here)
//   #/library               the style library (browse)
//   #/p/<project>/<tab>     a project; tab = studio | storyboard | timeline | script | media
//   #/setup  #/settings

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { BoardSummary, Busy, Setup, Status } from "../api/types";

export type ProjectTab = "studio" | "storyboard" | "timeline" | "script" | "media";
export type Route =
  | { view: "home" }
  | { view: "look" }
  | { view: "library" }
  | { view: "setup" }
  | { view: "settings" }
  | { view: "project"; project: string; tab: ProjectTab };

const TABS: ProjectTab[] = ["studio", "storyboard", "timeline", "script", "media"];

export function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  if (parts[0] === "p" && parts[1]) {
    const tab = (TABS as string[]).includes(parts[2]) ? (parts[2] as ProjectTab) : "studio";
    return { view: "project", project: parts[1], tab };
  }
  if (parts[0] === "look" || parts[0] === "library" || parts[0] === "setup" || parts[0] === "settings") return { view: parts[0] };
  return { view: "home" };
}
export function routeHash(r: Route): string {
  return r.view === "project" ? `#/p/${encodeURIComponent(r.project)}/${r.tab}` : r.view === "home" ? "#/" : `#/${r.view}`;
}

/** One row of the sidebar / home grid: chat session + project folder, merged. */
export interface ProjectItem {
  id: string;
  title: string;
  busy: Busy;
  pending: number;
  poster: string | null;
  live: boolean;
  lastActivity: number;
  pipeline: string | null;
  activeStage: string | null;
  awaitingHuman: boolean;
  summary: BoardSummary | null;
}

/** What Home hands to Pick a look. `project` is the new id (slug of the request). */
export interface Draft {
  text: string;
  pipeline: string; // a hint for the agent, e.g. "Product ad"
  format: "16:9" | "9:16" | "1:1";
  project: string;
  /** Files picked on Home; uploaded into the new project when Pick a look starts it. */
  files?: File[];
}

interface AppCtx {
  route: Route;
  go: (r: Route) => void;
  projects: ProjectItem[];
  refreshProjects: () => void;
  status: Status | null;
  setup: Setup | null;
  ready: boolean; // required setup checks pass: the chat is usable
  refreshSetup: (fresh?: boolean) => Promise<void>;
  draft: Draft | null;
  setDraft: (d: Draft | null) => void;
}
const Ctx = createContext<AppCtx | null>(null);

export function useApp(): AppCtx {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp outside <AppProvider>");
  return ctx;
}

/** "Make a 30s coffee ad!" -> "make-a-30s-coffee-ad" (unique against `taken`). */
export function slugFor(text: string, taken: string[]): string {
  const base = text.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "")
    .split("-").slice(0, 6).join("-").slice(0, 48).replace(/-+$/, "") || "video";
  let id = base.length >= 2 ? base : `video-${base}`;
  for (let i = 2; taken.includes(id); i++) id = `${base}-${i}`;
  return id;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [route, setRoute] = useState<Route>(() => parseHash(location.hash));
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const tick = useLive("*", ["files", "cards", "chat"], 5000, 20000);

  useEffect(() => {
    const on = () => setRoute(parseHash(location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const go = useCallback((r: Route) => {
    const h = routeHash(r);
    if (location.hash !== h) location.hash = h;
    else setRoute(r);
  }, []);

  const refreshProjects = useCallback(() => {
    Promise.all([api.projects(), api.boards().catch(() => [] as BoardSummary[])]).then(([entries, boards]) => {
      const byId = new Map(boards.map((b) => [b.project_id, b]));
      const ids = [...new Set([...entries.map((e) => e.id), ...boards.map((b) => b.project_id)])];
      const items = ids.map((id): ProjectItem => {
        const e = entries.find((x) => x.id === id);
        const b = byId.get(id) ?? null;
        return {
          id, title: b?.title || id, busy: e?.busy ?? null, pending: e?.pending ?? 0, poster: b?.poster ?? null,
          live: !!b?.live, lastActivity: b?.last_activity ?? 0, pipeline: b?.pipeline_type ?? null,
          activeStage: b?.active_stage ?? null, awaitingHuman: !!b?.awaiting_human, summary: b,
        };
      });
      items.sort((a, b) => Number(!!b.busy) - Number(!!a.busy) || b.pending - a.pending || b.lastActivity - a.lastActivity);
      loaded.current = true;
      setProjects(items);
    }).catch(() => {});
  }, []);
  useEffect(refreshProjects, [tick, refreshProjects]);

  // A new question or approval: the count in the title, and when the window is in the background a
  // Windows notification and a flashing taskbar button (the agent waits until someone answers).
  const loaded = useRef(false);
  const seen = useRef<Map<string, number> | null>(null);
  useEffect(() => {
    if (!loaded.current) return;
    const waiting = projects.reduce((n, p) => n + p.pending, 0);
    document.title = waiting ? `(${waiting}) Needs you · AI Director` : "AI Director";
    const before = seen.current;
    seen.current = new Map(projects.map((p) => [p.id, p.pending]));
    const grew = before && projects.find((p) => p.pending > (before.get(p.id) ?? 0));
    if (grew && (document.hidden || !document.hasFocus())) {
      api.attention("AI Director needs you", `${grew.title}: the agent is waiting for your answer.`).catch(() => {});
    }
  }, [projects]);

  useEffect(() => {
    const load = () => api.status().then(setStatus).catch(() => setStatus(null));
    load();
    const t = window.setInterval(load, 60000);
    return () => window.clearInterval(t);
  }, []);
  const refreshSetup = useCallback(async (fresh = false) => {
    try {
      setSetup(await api.setup(fresh));
    } catch {
      /* keep the last answer */
    }
  }, []);
  useEffect(() => {
    refreshSetup();
  }, [refreshSetup]);

  const value = useMemo<AppCtx>(() => ({
    route, go, projects, refreshProjects, status, setup, ready: setup ? setup.ready : true, refreshSetup, draft, setDraft,
  }), [route, go, projects, refreshProjects, status, setup, refreshSetup, draft]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

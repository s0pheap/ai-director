import { useEffect, useState } from "react";
import { api } from "./api/client";
import { useApp } from "./app/store";
import type { ProjectItem } from "./app/store";
import { Badge, Dot, Icon, IconButton, Logo, ago } from "./ui";
import type { IconName } from "./ui";
import { HomeScreen } from "./screens/home/HomeScreen";
import { LookScreen } from "./screens/look/LookScreen";
import { ProjectScreen } from "./screens/project/ProjectScreen";
import { SetupScreen } from "./screens/setup/SetupScreen";
import { SettingsScreen } from "./screens/settings/SettingsScreen";

export function App() {
  const { route, ready, setup } = useApp();
  const [menu, setMenu] = useState(false);
  useEffect(() => setMenu(false), [route]);

  // First run: until the required checks pass, everything but Settings leads to Setup.
  const gated = setup !== null && !ready && route.view !== "settings" && route.view !== "setup" && route.view !== "library";
  const view = gated ? { view: "setup" as const } : route;

  return (
    <div className="shell">
      <Sidebar open={menu} />
      <div className={`shell-scrim ${menu ? "open" : ""}`} onClick={() => setMenu(false)} />
      <div className="shell-main">
        <div className="shell-top">
          <IconButton icon="menu" label="Menu" onClick={() => setMenu(true)} />
          <b>AI Director</b>
        </div>
        <main className="shell-view" key={view.view === "project" ? `p:${view.project}` : view.view}>
          {view.view === "home" && <HomeScreen />}
          {view.view === "look" && <LookScreen mode="pick" />}
          {view.view === "library" && <LookScreen mode="browse" />}
          {view.view === "setup" && <SetupScreen />}
          {view.view === "settings" && <SettingsScreen />}
          {view.view === "project" && <ProjectScreen project={view.project} tab={view.tab} />}
        </main>
      </div>
    </div>
  );
}

const SEARCH_FROM = 5; // a shorter list needs no search box

function Sidebar({ open }: { open: boolean }) {
  const { route, go, projects, status, setup } = useApp();
  const waiting = projects.reduce((n, p) => n + p.pending, 0);
  const setupOpen = setup ? setup.checks.filter((c) => c.needed && !c.ok).length : 0;
  const nav: { id: "home" | "library" | "setup" | "settings"; label: string; icon: IconName; badge?: number }[] = [
    { id: "home", label: "New video", icon: "plus" },
    { id: "library", label: "Style library", icon: "library" },
    { id: "setup", label: "Setup", icon: "setup", badge: setupOpen },
    { id: "settings", label: "Settings", icon: "settings" },
  ];
  const [find, setFind] = useState("");
  const words = projects.length >= SEARCH_FROM ? find.trim().toLowerCase() : "";
  const shown = words ? projects.filter((p) => `${p.title} ${p.id}`.toLowerCase().includes(words)) : projects;
  const auth = status?.auth;
  const behind = useUpdateCount();
  return (
    <aside className={`side ${open ? "open" : ""}`} aria-label="Navigation">
      <div className="side-brand"><Logo /><b>AI Director</b></div>
      {nav.map((n) => (
        <button key={n.id} className={`side-nav ${route.view === n.id || (n.id === "home" && route.view === "look") ? "on" : ""}`} onClick={() => go({ view: n.id })}>
          <Icon name={n.icon} />{n.label}{n.badge ? <span style={{ marginLeft: "auto" }}><Badge n={n.badge} /></span> : null}
        </button>
      ))}
      <div className="side-head"><span>Projects</span>{waiting > 0 && <span>{waiting} waiting</span>}</div>
      {projects.length >= SEARCH_FROM && (
        <input type="search" className="input side-find" placeholder="Find a project" aria-label="Find a project" value={find}
          onChange={(e) => setFind(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setFind("")} />
      )}
      {projects.length === 0 && <div className="side-proj s muted" style={{ fontSize: 12 }}>No projects yet.</div>}
      {projects.length > 0 && shown.length === 0 && <div className="side-none">No project has “{find.trim()}” in its name.</div>}
      {shown.map((p) => <ProjectRow key={p.id} p={p} on={route.view === "project" && route.project === p.id} onClick={() => go({ view: "project", project: p.id, tab: "studio" })} />)}
      {behind > 0 && (
        <button className="side-update" onClick={() => (location.hash = "#/settings/updates")}>
          <Icon name="download" size={14} />Update available<span className="muted">{behind} new</span>
        </button>
      )}
      <div className="side-me">
        <Dot tone={auth?.loggedIn ? "run" : auth?.loggedIn === false ? "bad" : null} />
        <div>
          {auth?.loggedIn ? "Claude signed in" : auth?.loggedIn === false ? "Claude signed out" : "Checking Claude…"}
          <small>{auth?.loggedIn ? auth.authMethod || "" : auth?.message || ""}</small>
        </div>
      </div>
    </aside>
  );
}

function ProjectRow({ p, on, onClick }: { p: ProjectItem; on: boolean; onClick: () => void }) {
  const tone = p.pending ? "wait" : p.busy ? "run" : null;
  const sub = p.pending ? "Waiting for you" : p.busy ? "Working…" : p.activeStage ? p.activeStage.replace(/_/g, " ") : ago(p.lastActivity);
  return (
    <button className={`side-proj ${on ? "on" : ""}`} onClick={onClick} title={p.title}>
      <div className="t"><Dot tone={tone} /><span className="name">{p.title}</span>{p.pending > 0 && <span style={{ marginLeft: "auto" }}><Badge n={p.pending} /></span>}</div>
      <div className="s">{sub}</div>
    </button>
  );
}

/** How many changes GitHub has that this copy doesn't (checked once when the app starts). */
function useUpdateCount(): number {
  const [behind, setBehind] = useState(0);
  useEffect(() => {
    let alive = true;
    api.update()
      .then((u) => (u.checked ? u : api.checkUpdate()))
      .then((u) => alive && setBehind(u.remote?.behind ?? 0))
      .catch(() => {});
    return () => void (alive = false);
  }, []);
  return behind;
}

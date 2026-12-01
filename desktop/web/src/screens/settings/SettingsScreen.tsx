// OWNER: agent "setup" (see desktop/web/CONTRACT.md).
// Settings: provider keys (stored privately by the app; only a hint is ever shown), app limits and
// theme, the tool check, and import / export with the repo's .env.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api, errorText } from "../../api/client";
import type { AppField, AppSettings, EnvField, EnvSection, ImportResult, KeyCheck, KeyStatus, Settings, Tools } from "../../api/types";
import { useApp } from "../../app/store";
import { Button, Empty, Field, Icon, Modal, Pill, Progress, Segmented, Spinner, ago, getTheme, setTheme, useToast } from "../../ui";
import type { Theme } from "../../ui";
import "./settings.css";

import { UpdatesPanel } from "./UpdatesPanel";

type Tab = "keys" | "app" | "tools" | "env" | "updates";
const TABS: { id: Tab; label: string }[] = [
  { id: "keys", label: "Provider keys" },
  { id: "app", label: "App" },
  { id: "tools", label: "Tools" },
  { id: "env", label: "Import / export" },
  { id: "updates", label: "Updates" },
];
/** #/settings/updates opens that tab */
const tabFromHash = (): Tab => {
  const want = location.hash.split("/")[2];
  return TABS.some((t) => t.id === want) ? (want as Tab) : "keys";
};

export function SettingsScreen() {
  const { refreshSetup } = useApp();
  const [tab, setTab] = useState<Tab>(tabFromHash);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [tools, setTools] = useState<Tools | null>(null);
  const [error, setError] = useState<string | null>(null);
  const alive = useRef(true);
  const polling = useRef(false);

  const loadTools = useCallback(async () => {
    try {
      const t = await api.tools();
      if (alive.current) setTools({ ...t });
      return t;
    } catch {
      return null;
    }
  }, []);

  /** After a key changes the server re-checks which tools work; follow it until it is done. */
  const followTools = useCallback(async () => {
    if (polling.current) return;
    polling.current = true;
    try {
      for (let i = 0; i < 60 && alive.current; i++) {
        await new Promise((r) => setTimeout(r, i === 0 ? 400 : 2000));
        const t = await loadTools();
        if (t && !t.building) break;
      }
      if (alive.current) refreshSetup();
    } finally {
      polling.current = false;
    }
  }, [loadTools, refreshSetup]);

  const load = useCallback(async () => {
    try {
      const s = await api.settings();
      if (alive.current) {
        setSettings({ ...s, status: { ...s.status } });
        setError(null);
      }
    } catch (e) {
      if (alive.current) setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    load();
    loadTools().then((t) => { if (t?.building) followTools(); });
    return () => {
      alive.current = false;
    };
  }, [load, loadTools, followTools]);

  const onStatus = useCallback((status: Settings["status"]) => {
    setSettings((s) => (s ? { ...s, status: { ...status }, stored_count: Object.values(status).filter((x) => x.set).length } : s));
    followTools();
  }, [followTools]);

  return (
    <div className="settings">
      <h1 className="settings-title">Settings</h1>
      <p className="settings-lead">
        Keys stay on this PC, kept privately by the app and handed only to the tools that call each provider.
        The agent never sees them, and this page shows only their last few characters.
      </p>
      <div className="settings-tabs">
        <Segmented options={TABS} value={tab} onChange={setTab} />
      </div>

      {error && !settings && <Empty title="Settings did not load" action={<Button icon="refresh" onClick={load}>Try again</Button>}>{error}</Empty>}
      {!error && !settings && <div className="settings-loading"><Spinner /> Loading…</div>}
      {settings && tab === "keys" && <KeysPanel settings={settings} tools={tools} onStatus={onStatus} />}
      {settings && tab === "app" && (
        <AppPanel settings={settings} onSaved={(app) => setSettings((s) => (s ? { ...s, app } : s))} />
      )}
      {tab === "tools" && <ToolsPanel tools={tools} onRefresh={async () => { await api.refreshTools(); await loadTools(); followTools(); }} />}
      {settings && tab === "env" && <EnvPanel settings={settings} onImported={() => { load(); followTools(); }} />}
      {tab === "updates" && <UpdatesPanel />}
    </div>
  );
}

// ---------------------------------------------------------------- helpers
const UPPER = new Set(["API", "URL", "ID", "TTS", "AI", "LLM", "GPU", "CN", "AWS", "S3", "HF", "SFX"]);
/** "ELEVENLABS_API_KEY" -> "Elevenlabs API key", "FAL_KEY" -> "FAL key". */
function keyLabel(key: string): string {
  return key.split(/_+/).filter(Boolean).map((w, i) => {
    if (UPPER.has(w)) return w;
    if (i === 0) return w.length <= 4 ? w : w.charAt(0) + w.slice(1).toLowerCase();
    return w.toLowerCase();
  }).join(" ");
}

/** Plain text with its web links made clickable. */
function Linked({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(/https?:\/\/[^\s)>\]]+/g)) {
    const url = m[0].replace(/[.,;:]+$/, "");
    out.push(text.slice(last, m.index), (
      <a key={m.index} href={url} target="_blank" rel="noopener noreferrer">{url.replace(/^https?:\/\//, "").replace(/\/$/, "")}</a>
    ));
    last = (m.index ?? 0) + url.length;
  }
  out.push(text.slice(last));
  return <>{out}</>;
}

const isSet = (st: KeyStatus | undefined) => !!st && st.set;
const hintOf = (st: KeyStatus | undefined) => (st && st.set && "hint" in st ? st.hint : "");
/** Only for fields that are not secret: never read a secret's value even if one arrives. */
const plainValue = (f: EnvField, st: KeyStatus | undefined) => (f.kind !== "secret" && st && st.set && "value" in st ? st.value : "");

// ---------------------------------------------------------------- Provider keys
function KeysPanel({ settings, tools, onStatus }: { settings: Settings; tools: Tools | null; onStatus: (s: Settings["status"]) => void }) {
  const [filter, setFilter] = useState("");
  const q = filter.trim().toLowerCase();
  const sections = useMemo(() => settings.sections.filter((s) => {
    if (!q) return true;
    const hay = `${s.title} ${s.help} ${s.fields.map((f) => `${f.key} ${keyLabel(f.key)} ${f.help}`).join(" ")}`.toLowerCase();
    return hay.includes(q);
  }), [settings.sections, q]);
  const connected = settings.sections.filter((s) => s.fields.some((f) => f.kind === "secret" && isSet(settings.status[f.key]))).length;

  return (
    <div className="settings-panel">
      <div className="settings-keys-top">
        <input className="input settings-search" type="search" placeholder="Find a provider" aria-label="Find a provider"
          value={filter} onChange={(e) => setFilter(e.target.value)} />
        <span className="muted settings-summary">
          {connected} of {settings.sections.length} providers connected
          {tools ? ` · ${tools.available} of ${tools.total} tools ready` : ""}
          {tools?.building ? " · checking…" : ""}
        </span>
      </div>
      {sections.length === 0 && <Empty title="No provider matches">Try another word.</Empty>}
      {sections.map((s) => <SectionCard key={s.title} section={s} status={settings.status} tools={tools} onStatus={onStatus} />)}
    </div>
  );
}

function SectionCard({ section, status, tools, onStatus }: {
  section: EnvSection; status: Settings["status"]; tools: Tools | null; onStatus: (s: Settings["status"]) => void;
}) {
  const secret = section.fields.find((f) => f.kind === "secret" && isSet(status[f.key]));
  const setCount = section.fields.filter((f) => isSet(status[f.key])).length;
  const hasSecret = section.fields.some((f) => f.kind === "secret");
  const solo = section.fields.length === 1;
  return (
    <section className="settings-card">
      <header className="settings-card-head">
        <h2>{section.title}</h2>
        {secret ? <Pill tone="ok">Connected {hintOf(status[secret.key])}</Pill>
          : setCount && !hasSecret ? <Pill>{setCount} of {section.fields.length} set</Pill> : <Pill>Not set</Pill>}
      </header>
      {section.help && <p className="settings-card-help"><Linked text={section.help} /></p>}
      <div className="settings-fields">
        {section.fields.map((f) => (
          <FieldRow key={f.key} f={f} solo={solo} st={status[f.key]} unlocks={tools?.unlocks[f.key] ?? []} onStatus={onStatus} />
        ))}
      </div>
    </section>
  );
}

function FieldRow({ f, solo, st, unlocks, onStatus }: {
  f: EnvField; solo: boolean; st: KeyStatus | undefined; unlocks: { name: string; available: boolean }[]; onStatus: (s: Settings["status"]) => void;
}) {
  const toast = useToast();
  const saved = plainValue(f, st);
  const [draft, setDraft] = useState(f.kind === "secret" ? "" : saved);
  const [busy, setBusy] = useState<"save" | "clear" | "test" | null>(null);
  const [check, setCheck] = useState<KeyCheck | { error: string } | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const id = `settings-f-${f.key}`;
  const set = isSet(st);

  useEffect(() => {
    if (f.kind !== "secret") setDraft(saved);
  }, [saved, f.kind]);

  const save = async (value: string | null, what: "save" | "clear") => {
    setBusy(what);
    setCheck(null);
    try {
      const r = await api.saveKeys({ [f.key]: value });
      if (f.kind === "secret") setDraft("");
      onStatus(r.status);
      toast(value === null ? `${keyLabel(f.key)} removed` : `${keyLabel(f.key)} saved`);
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setBusy(null);
    }
  };
  const test = async () => {
    setBusy("test");
    setCheck(null);
    try {
      setCheck(await api.checkKey(f.key));
    } catch (e) {
      setCheck({ error: errorText(e) });
    } finally {
      setBusy(null);
    }
  };

  const label = (
    <span className="settings-field-name">
      {keyLabel(f.key)}
      <code>{f.key}</code>
      {f.optional && <Pill>optional</Pill>}
      {f.kind === "secret" && !solo && (set ? <Pill tone="ok">Set {hintOf(st)}</Pill> : <Pill>Not set</Pill>)}
    </span>
  );
  const help = f.help || f.links.length ? (
    <>
      {f.help && <Linked text={f.help} />}
      {f.links.map((l) => (
        <a key={l} className="settings-link" href={l} target="_blank" rel="noopener noreferrer">
          <Icon name="external" size={11} />{l.replace(/^https?:\/\//, "").replace(/\/$/, "")}
        </a>
      ))}
    </>
  ) : undefined;

  let control: ReactNode;
  if (f.kind === "bool") {
    const value = saved === "true" || saved === "false" ? saved : "";
    control = (
      <div className="settings-line">
        <Segmented
          options={[{ id: "", label: `Default${f.default ? ` (${f.default === "true" ? "on" : f.default === "false" ? "off" : f.default})` : ""}` }, { id: "true", label: "On" }, { id: "false", label: "Off" }]}
          value={value} onChange={(v) => v !== value && save(v || null, "save")} />
        {busy && <Spinner />}
      </div>
    );
  } else {
    const secret = f.kind === "secret";
    const dirty = secret ? draft.trim().length > 0 : draft.trim() !== saved;
    control = (
      <form className="settings-line" onSubmit={(e) => { e.preventDefault(); if (dirty) save(draft.trim() || null, "save"); }}>
        <input id={id} className={`input ${secret || f.kind === "path" || f.kind === "url" ? "mono" : ""}`}
          type={secret ? "password" : "text"} autoComplete={secret ? "new-password" : "off"} spellCheck={false}
          value={draft} onChange={(e) => setDraft(e.target.value)}
          placeholder={secret ? (set ? "Paste a new key to replace it" : `Paste your ${keyLabel(f.key)}`) : f.default ? `Default: ${f.default}` : f.kind === "path" ? "Path to the file" : "Not set"} />
        <Button type="submit" variant={dirty ? "primary" : "default"} disabled={!dirty} busy={busy === "save"}>Save</Button>
        {secret && set && <Button onClick={test} busy={busy === "test"}>Test</Button>}
        {set && <Button variant="ghost" onClick={() => (secret ? setConfirmClear(true) : save(null, "clear"))} busy={busy === "clear"}>{secret ? "Clear" : "Reset"}</Button>}
      </form>
    );
  }

  return (
    <div className="settings-field">
      <Field label={label} help={help} htmlFor={f.kind === "bool" ? undefined : id}>{control}</Field>
      {check && (
        "error" in check ? <div className="settings-check bad">{check.error}</div> : (
          <div className={`settings-check ${check.ok ? "ok" : "bad"}`}>
            <Icon name={check.ok ? "check" : "x"} size={13} />
            <div>
              {check.detail}
              {check.tools.filter((t) => !t.available && t.reason).slice(0, 3).map((t) => (
                <small key={t.name}><code>{t.name}</code>: {t.reason}</small>
              ))}
            </div>
          </div>
        )
      )}
      {unlocks.length > 0 && (
        <div className="settings-unlocks">
          <span>Unlocks</span>
          {unlocks.map((t) => (
            <span key={t.name} className={`settings-tool ${t.available ? "ok" : ""}`} title={t.available ? "Ready" : "Not ready yet"}>{t.name}</span>
          ))}
        </div>
      )}
      {confirmClear && (
        <Modal title={`Remove ${keyLabel(f.key)}?`} onClose={() => setConfirmClear(false)} actions={<>
          <Button variant="ghost" onClick={() => setConfirmClear(false)}>Keep it</Button>
          <Button variant="danger" onClick={() => { setConfirmClear(false); save(null, "clear"); }}>Remove</Button>
        </>}>
          <p className="settings-modal-text">The app forgets this key. Tools that need it stop working until you paste it again.</p>
        </Modal>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- App
function AppPanel({ settings, onSaved }: { settings: Settings; onSaved: (app: AppSettings) => void }) {
  const toast = useToast();
  const toDraft = (app: AppSettings) => Object.fromEntries(settings.app_fields.map((f) => [f.name, String(app[f.name] ?? "")]));
  const [draft, setDraft] = useState<Record<string, string>>(() => toDraft(settings.app));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [theme, setThemeState] = useState<Theme>(getTheme);

  const problem = (f: AppField): string | null => {
    if (f.kind !== "number") return null;
    const raw = draft[f.name]?.trim() ?? "";
    const n = Number(raw);
    if (raw === "" || !Number.isFinite(n)) return "Enter a number.";
    if (f.min != null && n < f.min) return `At least ${f.min}.`;
    if (f.max != null && n > f.max) return `At most ${f.max}.`;
    return null;
  };
  const invalid = settings.app_fields.some((f) => problem(f));
  const dirty = settings.app_fields.some((f) => (draft[f.name] ?? "") !== String(settings.app[f.name] ?? ""));

  const save = async () => {
    setBusy(true);
    setNote(null);
    try {
      const body: Partial<AppSettings> = {};
      for (const f of settings.app_fields) {
        const v = draft[f.name] ?? "";
        (body as Record<string, unknown>)[f.name] = f.kind === "number" ? Number(v) : f.kind === "bool" ? v === "true" : v.trim();
      }
      const r = await api.saveApp(body);
      onSaved(r.app);
      setDraft(toDraft(r.app));
      setNote("Saved. Used from the next message.");
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="settings-panel">
      <section className="settings-card">
        <header className="settings-card-head"><h2>Look</h2></header>
        <Field label="Theme" help="Dark like an edit suite, light, or follow Windows.">
          <Segmented<Theme> options={[{ id: "dark", label: "Dark" }, { id: "light", label: "Light" }, { id: "system", label: "Follow Windows" }]}
            value={theme} onChange={(t) => { setTheme(t); setThemeState(t); }} />
        </Field>
      </section>

      <section className="settings-card">
        <header className="settings-card-head"><h2>Limits for each turn</h2></header>
        <p className="settings-card-help">How the agent's work is capped, and how much it asks first. Paid tools ask before they spend, except in Full auto.</p>
        <form className="settings-grid" onSubmit={(e) => { e.preventDefault(); if (!invalid && dirty) save(); }}>
          {settings.app_fields.map((f) => {
            const id = `settings-app-${f.name}`;
            const err = problem(f);
            return (
              <Field key={f.name} label={f.label} help={f.help} htmlFor={id} error={err}>
                {f.choices ? (
                  <select id={id} className="select" value={draft[f.name] ?? ""} onChange={(e) => setDraft((d) => ({ ...d, [f.name]: e.target.value }))}>
                    {f.choices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                    {!f.choices.some((c) => c.value === (draft[f.name] ?? "")) && <option value={draft[f.name]}>{draft[f.name]}</option>}
                  </select>
                ) : f.kind === "bool" ? (
                  <select id={id} className="select" value={draft[f.name]} onChange={(e) => setDraft((d) => ({ ...d, [f.name]: e.target.value }))}>
                    <option value="true">On</option>
                    <option value="false">Off</option>
                  </select>
                ) : (
                  <input id={id} className="input" type={f.kind === "number" ? "number" : "text"} inputMode={f.kind === "number" ? "decimal" : undefined}
                    min={f.min ?? undefined} max={f.max ?? undefined} step="any" value={draft[f.name] ?? ""} aria-invalid={!!err}
                    placeholder={f.kind === "text" ? (f.default ? String(f.default) : "Claude Code's default") : undefined}
                    onChange={(e) => setDraft((d) => ({ ...d, [f.name]: e.target.value }))} />
                )}
              </Field>
            );
          })}
          <div className="settings-actions">
            <Button type="submit" variant={dirty && !invalid ? "primary" : "default"} disabled={invalid || !dirty} busy={busy}>Save</Button>
            {dirty && <Button variant="ghost" onClick={() => { setDraft(toDraft(settings.app)); setNote(null); }}>Undo changes</Button>}
            {note && !dirty && <span className="settings-note"><Icon name="check" size={13} />{note}</span>}
          </div>
        </form>
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- Tools
function errorLine(e: unknown): string {
  if (typeof e === "string") return e;
  if (e && typeof e === "object") {
    const o = e as Record<string, unknown>;
    const name = o.name ?? o.tool ?? o.module;
    const msg = o.error ?? o.reason ?? o.message;
    if (name || msg) return [name, msg].filter(Boolean).map(String).join(": ");
  }
  try {
    return JSON.stringify(e);
  } catch {
    return String(e);
  }
}

function ToolsPanel({ tools, onRefresh }: { tools: Tools | null; onRefresh: () => Promise<void> }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  if (!tools) return <div className="settings-loading"><Spinner /> Loading…</div>;
  const refresh = async () => {
    setBusy(true);
    try {
      await onRefresh();
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setBusy(false);
    }
  };
  const keys = Object.entries(tools.unlocks);
  return (
    <div className="settings-panel">
      <section className="settings-card">
        <header className="settings-card-head">
          <h2>Tools the agent can use</h2>
          <Button icon="refresh" busy={busy || tools.building} onClick={refresh}>{tools.building ? "Checking…" : "Check again"}</Button>
        </header>
        <div className="settings-tools-count">
          <b className="settings-big">{tools.available}</b>
          <span>of {tools.total} tools ready</span>
        </div>
        <Progress value={tools.building ? null : tools.total ? tools.available / tools.total : 0} />
        <p className="settings-card-help settings-tools-when">
          {tools.building ? "Checking which tools work on this PC…" : `Checked ${ago(tools.built)}.`} Most tools wait for a provider key or a program from Setup.
        </p>
      </section>

      {tools.errors.length > 0 && (
        <section className="settings-card settings-card-bad">
          <header className="settings-card-head"><h2>{tools.errors.length} tool{tools.errors.length === 1 ? "" : "s"} could not be loaded</h2></header>
          <ul className="settings-errors">
            {tools.errors.map((e, i) => <li key={i}>{errorLine(e)}</li>)}
          </ul>
        </section>
      )}

      {keys.length > 0 && (
        <section className="settings-card">
          <header className="settings-card-head"><h2>What each key unlocks</h2></header>
          <div className="settings-unlock-list">
            {keys.map(([key, list]) => (
              <div key={key} className="settings-unlock-row">
                <span className="settings-unlock-key">{keyLabel(key)}</span>
                <div className="settings-unlocks">
                  {list.map((t) => <span key={t.name} className={`settings-tool ${t.available ? "ok" : ""}`}>{t.name}</span>)}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- Import / export
function EnvPanel({ settings, onImported }: { settings: Settings; onImported: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState<"file" | "import" | "export" | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [imported, setImported] = useState<string[] | null>(null);
  const [fromFile, setFromFile] = useState<(ImportResult & { name: string }) | null>(null);
  const [clip, setClip] = useState<{ name: string; seconds: number } | null>(null);
  const picker = useRef<HTMLInputElement>(null);

  // the team sends a .env (keys) and a .wav (the voice clip); either or both can be chosen at once
  const importFiles = async (files: File[]) => {
    if (!files.length) return;
    setBusy("file");
    let changed = false;
    for (const file of files) {
      try {
        if (/\.wav$/i.test(file.name)) {
          const r = await api.uploadVoiceClip(file);
          setClip({ name: file.name, seconds: r.voice_clip.seconds });
          toast(`Voice clip set from ${file.name}`);
          changed = true;
        } else {
          if (file.size > 200_000) throw new Error(`${file.name} is too big to be a .env file.`);
          const r = await api.importEnvFile(await file.text());
          setFromFile({ ...r, name: file.name });
          if (r.imported.length) {
            toast(`Imported ${r.imported.length} setting${r.imported.length === 1 ? "" : "s"} from ${file.name}`);
            changed = true;
          }
        }
      } catch (e) {
        toast(errorText(e), "bad");
      }
    }
    setBusy(null);
    if (picker.current) picker.current.value = "";
    if (changed) onImported();
  };
  const [exported, setExported] = useState<{ n: number; path: string } | null>(null);

  const doImport = async () => {
    setBusy("import");
    try {
      const r = await api.importEnv();
      setImported(r.imported);
      onImported();
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setBusy(null);
    }
  };
  const doExport = async () => {
    setConfirm(false);
    setBusy("export");
    try {
      const r = await api.exportEnv();
      setExported({ n: r.exported.length, path: r.path });
    } catch (e) {
      toast(errorText(e), "bad");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="settings-panel">
      <section className="settings-card">
        <p className="settings-explain">
          The app keeps your keys in its own private store on this PC, not in a file inside the project folder.
          {" "}{settings.stored_count ? `${settings.stored_count} setting${settings.stored_count === 1 ? " is" : "s are"} stored now.` : "Nothing is stored yet."}
          {" "}If you used OpenMontage from a terminal before, your keys may be in the project's <code>.env</code> file: import copies them in.
        </p>
      </section>

      <section className="settings-card">
        <header className="settings-card-head">
          <h2>Import from your team</h2>
          <Button variant="primary" icon="download" busy={busy === "file"} onClick={() => picker.current?.click()}>Choose files…</Button>
          <input ref={picker} type="file" multiple accept=".env,.txt,.wav,text/plain,audio/wav" hidden
            onChange={(e) => importFiles(Array.from(e.target.files ?? []))} />
        </header>
        <p className="settings-card-help">
          Got a .env file and a voice clip (.wav) from your team? Choose both here. The .env's keys and addresses
          are copied into the app, replacing the ones with the same names (empty lines don't clear anything); the
          clip becomes the voice the Lab voice speaks in. Afterwards you can delete the files.
          {" "}{settings.voice_clip ? `Voice clip: set (${settings.voice_clip.seconds.toFixed(1)} s).` : "Voice clip: none yet."}
        </p>
        {clip && <div className="settings-result">Voice clip set from <code>{clip.name}</code> ({clip.seconds.toFixed(1)} s)</div>}
        {fromFile && (
          <div className="settings-result">
            {fromFile.imported.length
              ? <>Imported {fromFile.imported.length} from <code>{fromFile.name}</code>: {fromFile.imported.map((k) => <code key={k}>{k}</code>)}</>
              : <>No settings with values in <code>{fromFile.name}</code>.</>}
            {fromFile.missing_files.length > 0 && (
              <div className="muted">Skipped (the file it names isn't on this PC): {fromFile.missing_files.map((k) => <code key={k}>{k}</code>)}</div>
            )}
            {fromFile.unknown.length > 0 && (
              <div className="muted">Not settings in this app, ignored: {fromFile.unknown.map((k) => <code key={k}>{k}</code>)}</div>
            )}
          </div>
        )}
      </section>

      <section className="settings-card">
        <header className="settings-card-head">
          <h2>Import from the project's .env</h2>
          <Button icon="download" busy={busy === "import"} disabled={!settings.env_file_exists} onClick={doImport}>Import</Button>
        </header>
        <p className="settings-card-help">
          {settings.env_file_exists
            ? "Copies the values from the project's .env into the app. Keys you already set here are replaced by the file's."
            : "There is no .env file in the project folder, so there is nothing to import."}
        </p>
        {imported && (
          <div className="settings-result">
            {imported.length
              ? <>Imported {imported.length}: {imported.map((k) => <code key={k}>{k}</code>)}</>
              : "The .env file has no values to import."}
          </div>
        )}
      </section>

      <section className="settings-card">
        <header className="settings-card-head">
          <h2>Export to .env</h2>
          <Button icon="upload" busy={busy === "export"} onClick={() => setConfirm(true)}>Export…</Button>
        </header>
        <p className="settings-card-help">
          Writes the stored settings into the project's .env, for using OpenMontage from a terminal. The keys are then
          in a plain file: keep it private and out of anything you share. Other lines in the file are kept.
        </p>
        {exported && <div className="settings-result">Wrote {exported.n} setting{exported.n === 1 ? "" : "s"} to <code>{exported.path}</code></div>}
      </section>

      {confirm && (
        <Modal title="Write your keys to .env?" onClose={() => setConfirm(false)} actions={<>
          <Button variant="ghost" onClick={() => setConfirm(false)}>Cancel</Button>
          <Button variant="accent" onClick={doExport}>Write .env</Button>
        </>}>
          <p className="settings-modal-text">
            Your stored keys will be written as plain text into the project's .env file. Only do this if you run
            OpenMontage from a terminal, and never share or upload that file.
          </p>
        </Modal>
      )}
    </div>
  );
}

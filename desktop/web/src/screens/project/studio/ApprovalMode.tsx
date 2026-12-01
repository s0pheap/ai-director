// The approvals switch beside the chat box: Ask / Auto / Full auto (Settings > App > Approving
// commands, the same setting). The agent's approval check reads it on every request, so a switch
// applies at once, even in the middle of a run.

import { useEffect, useState } from "react";
import { api, errorText } from "../../../api/client";
import type { AppSettings } from "../../../api/types";
import { useApp } from "../../../app/store";
import { useToast } from "../../../ui";

type Mode = AppSettings["approvals"];
const MODES: { id: Mode; label: string; title: string }[] = [
  { id: "ask", label: "Ask me", title: "Commands outside the everyday ones wait for your OK." },
  { id: "auto", label: "Auto", title: "Runs commands by itself. Still asks before deleting files, changing git or Windows, and paid steps." },
  { id: "full", label: "Full auto", title: "Never asks before a command or a paid step. Secret files stay blocked; stage reviews still wait for you." },
];

export function ApprovalMode() {
  const { status } = useApp();
  const toast = useToast();
  const [mode, setMode] = useState<Mode>(status?.app.approvals ?? "ask");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (status?.app.approvals) setMode(status.app.approvals); }, [status?.app.approvals]);
  useEffect(() => { api.status().then((s) => setMode(s.app.approvals ?? "ask")).catch(() => {}); }, []); // changed in Settings meanwhile

  const change = async (next: Mode) => {
    const before = mode;
    setMode(next);
    setBusy(true);
    try {
      setMode((await api.saveApp({ approvals: next })).app.approvals);
      toast(next === "ask" ? "The agent asks before commands again" : next === "auto"
        ? "Auto: the agent runs commands by itself (asks only before deleting, git, Windows changes, paid steps)"
        : "Full auto: the agent never asks before commands or paid steps");
    } catch (e) {
      setMode(before);
      toast(errorText(e), "bad");
    } finally {
      setBusy(false);
    }
  };

  const now = MODES.find((m) => m.id === mode) ?? MODES[0];
  return (
    <label className={`studio-mode ${mode}`} title={now.title}>
      <span className="sr-only">Approving commands</span>
      <select value={mode} disabled={busy} onChange={(e) => change(e.target.value as Mode)}>
        {MODES.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
      </select>
    </label>
  );
}

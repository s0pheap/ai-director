// Live updates: one EventSource to /api/stream for the whole page.
//
//   const tick = useLive(project, ["chat", "cards"]);   // number that changes when it should refetch
//   useEffect(() => { load(); }, [tick]);
//
// Falls back to a steady poll when the stream is down (and in mock mode), so screens never need
// their own timers.

import { useEffect, useState } from "react";
import type { LiveNotice } from "./types";
import { MOCK } from "./client";

type Kind = "files" | "chat" | "cards";
type Listener = (n: LiveNotice) => void;

const listeners = new Set<Listener>();
let source: EventSource | null = null;
let connected = false;
let retry: number | undefined;

function connect() {
  if (MOCK || source || typeof EventSource === "undefined") return;
  source = new EventSource("/api/stream");
  source.onopen = () => (connected = true);
  source.onmessage = (e) => {
    try {
      const notice = JSON.parse(e.data) as LiveNotice;
      listeners.forEach((l) => l(notice));
    } catch {
      /* ignore a bad line */
    }
  };
  source.onerror = () => {
    connected = false;
    source?.close();
    source = null;
    window.clearTimeout(retry);
    retry = window.setTimeout(connect, 3000);
  };
}

export function liveConnected(): boolean {
  return connected;
}

/**
 * A counter that increases whenever something of `kinds` changes for `project`
 * (or for any project when `project` is "*"). Also ticks every `pollMs` while the stream is down,
 * and every `slowMs` regardless, as a safety net.
 */
export function useLive(project: string | null, kinds: Kind[], pollMs = 2000, slowMs = 15000): number {
  const [tick, setTick] = useState(0);
  const key = kinds.join(",");
  useEffect(() => {
    if (!project) return;
    connect();
    const wanted = new Set(key.split(","));
    const bump = () => setTick((t) => t + 1);
    const listener: Listener = (n) => {
      if (n.type === "hello") return bump();
      if (wanted.has(n.type) && (project === "*" || n.project === project)) bump();
    };
    listeners.add(listener);
    let last = Date.now();
    const timer = window.setInterval(() => {
      const now = Date.now();
      if (!connected ? now - last >= pollMs : now - last >= slowMs) {
        last = now;
        bump();
      }
    }, 500);
    return () => {
      listeners.delete(listener);
      window.clearInterval(timer);
    };
  }, [project, key, pollMs, slowMs]);
  return tick;
}

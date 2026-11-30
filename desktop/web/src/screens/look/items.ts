// What the Look screens show: one union over the four library sources, plus helpers.

import type { ChannelVideo, LemoStyle, Library, LookKind, OpenMontageStyle, Reference } from "../../api/types";

export type TabId = "lemo" | "openmontage" | "youtube" | "references";
export type Item =
  | { tab: "lemo"; key: string; v: LemoStyle }
  | { tab: "openmontage"; key: string; v: OpenMontageStyle }
  | { tab: "youtube"; key: string; v: ChannelVideo }
  | { tab: "references"; key: string; v: Reference };

export const AGENT = "agent";

export function itemsOf(lib: Library | null, tab: TabId): Item[] {
  if (!lib) return [];
  if (tab === "lemo") return lib.lemo.map((v) => ({ tab, key: v.id, v }));
  if (tab === "openmontage") return lib.openmontage.map((v) => ({ tab, key: v.id, v }));
  if (tab === "youtube") return lib.youtube.map((v) => ({ tab, key: v.id, v }));
  return lib.references.map((v) => ({ tab, key: v.id, v }));
}

export function findItem(lib: Library | null, key: string | null): Item | null {
  if (!lib || !key) return null;
  for (const tab of ["lemo", "openmontage", "youtube", "references"] as TabId[]) {
    const hit = itemsOf(lib, tab).find((i) => i.key === key);
    if (hit) return hit;
  }
  return null;
}

export function nameOf(i: Item): string {
  return i.tab === "youtube" ? i.v.title : i.v.name;
}

/** The words the search box matches: the name first, then a little context. */
function haystack(i: Item): string {
  switch (i.tab) {
    case "lemo": return [i.v.name, i.v.category, ...i.v.uses].join(" ");
    case "openmontage": return [i.v.name, i.v.mood].join(" ");
    case "youtube": return i.v.title;
    case "references": return i.v.name;
  }
}
export function matches(i: Item, q: string): boolean {
  if (!q) return true;
  const text = haystack(i).toLowerCase();
  return q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => text.includes(w));
}

/** The family line shown under a name. */
export function familyOf(i: Item): string {
  switch (i.tab) {
    case "lemo": return i.v.category ? `Lemo-Opuscar · ${i.v.category}` : "Lemo-Opuscar";
    case "openmontage": return "OpenMontage style";
    case "youtube": return `YouTube · ${i.v.channel || "@OpenMontage"}`;
    case "references": return i.v.kind === "upload" ? "Your reference · uploaded video" : "Your reference · YouTube link";
  }
}

/** What api.send gets as the look. */
export function lookOf(i: Item | null): { kind: LookKind; id?: string; name?: string } {
  if (!i) return { kind: "agent", name: "Agent's choice" };
  switch (i.tab) {
    case "lemo": return { kind: "lemo", id: i.v.slug, name: i.v.name };
    case "openmontage": return { kind: "openmontage", id: i.v.slug, name: i.v.name };
    case "youtube": return { kind: "youtube", id: i.v.video_id, name: i.v.title };
    case "references": return { kind: "reference", id: i.v.id, name: i.v.name };
  }
}

/** Name of a tagged style ("lemo:watercolor" -> "Watercolor"). */
export function styleName(lib: Library | null, id: string | null | undefined): string | null {
  if (!lib || !id) return null;
  return lib.lemo.find((s) => s.id === id)?.name ?? lib.openmontage.find((s) => s.id === id)?.name ?? id.split(":").pop() ?? null;
}

export const ytThumb = (videoId: string) => `https://i.ytimg.com/vi/${encodeURIComponent(videoId)}/hqdefault.jpg`;

export function shortDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

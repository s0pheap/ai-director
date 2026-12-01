// OWNER: agent "studio" (see desktop/web/CONTRACT.md).
// Attaching files to a message (slides, PDFs, Word, text, pictures): the paperclip button, the
// chips under the text box, and dropping files on the box. Home keeps the files until Pick a look
// starts the project; the Studio tab uploads them at once (api.attach) and sends their paths.

import { useRef, useState } from "react";
import type { DragEvent } from "react";
import { Icon, IconButton, Spinner } from "../../../ui";
import "./attach.css";

export const ACCEPT = ".pdf,.pptx,.docx,.txt,.md,.csv,.json,.png,.jpg,.jpeg,.webp,.gif";
const OK = /\.(pdf|pptx|docx|txt|md|csv|json|png|jpe?g|webp|gif)$/i;
const OLD = /\.(ppt|doc|key|pages)$/i;
export const MAX_FILES = 10;
export const MAX_MB = 100;

/** Splits picked files into ones we take and a reason for each one we don't. */
export function checkFiles(files: File[], already: number): { ok: File[]; problems: string[] } {
  const ok: File[] = [];
  const problems: string[] = [];
  for (const f of files) {
    if (OLD.test(f.name)) problems.push(`${f.name}: save it as .pptx, .docx or PDF first`);
    else if (!OK.test(f.name)) problems.push(`${f.name}: attach slides (.pptx), PDFs, Word (.docx), text or pictures`);
    else if (f.size > MAX_MB * 1024 * 1024) problems.push(`${f.name}: bigger than ${MAX_MB} MB`);
    else if (already + ok.length >= MAX_FILES) problems.push(`${f.name}: at most ${MAX_FILES} files per message`);
    else ok.push(f);
  }
  return { ok, problems };
}

export function AttachButton({ onFiles, disabled }: { onFiles: (files: File[]) => void; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPT}
        hidden
        onChange={(e) => {
          const files = Array.from(e.target.files || []);
          e.target.value = "";
          if (files.length) onFiles(files);
        }}
      />
      <IconButton
        type="button"
        icon="clip"
        size="sm"
        label="Attach slides, PDFs, documents or pictures"
        title="Attach slides, PDFs, documents or pictures"
        disabled={disabled}
        onClick={() => input.current?.click()}
        className="attach-btn"
      />
    </>
  );
}

export interface AttachItem {
  key: string;
  name: string;
  state: "uploading" | "ready" | "failed";
  path?: string;
}

const KIND: [RegExp, string][] = [[/\.pptx$/i, "Slides"], [/\.pdf$/i, "PDF"], [/\.docx$/i, "Word"],
  [/\.(png|jpe?g|webp|gif)$/i, "Picture"], [/./, "Text"]];
export const kindOf = (name: string) => KIND.find(([rx]) => rx.test(name))?.[1] || "File";

export function AttachChips({ items, onRemove }: { items: AttachItem[]; onRemove: (key: string) => void }) {
  if (!items.length) return null;
  return (
    <ul className="attach-chips" aria-label="Attached files">
      {items.map((it) => (
        <li key={it.key} className={`attach-chip ${it.state}`} title={it.name}>
          {it.state === "uploading" ? <Spinner /> : <Icon name={it.state === "failed" ? "x" : "clip"} size={12} />}
          <span className="attach-kind">{kindOf(it.name)}</span>
          <span className="attach-name">{it.name}</span>
          <button type="button" className="attach-x" aria-label={`Remove ${it.name}`} onClick={() => onRemove(it.key)}>
            <Icon name="x" size={11} />
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Drop files on a box: returns props for the box and whether something is being dragged over it. */
export function useDropFiles(onFiles: (files: File[]) => void, disabled?: boolean) {
  const [over, setOver] = useState(false);
  const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer.types).includes("Files");
  const props = {
    onDragOver: (e: DragEvent) => {
      if (disabled || !hasFiles(e)) return;
      e.preventDefault();
      setOver(true);
    },
    onDragLeave: (e: DragEvent) => {
      if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node)) setOver(false);
    },
    onDrop: (e: DragEvent) => {
      if (disabled || !hasFiles(e)) return;
      e.preventDefault();
      setOver(false);
      const files = Array.from(e.dataTransfer.files);
      if (files.length) onFiles(files);
    },
  };
  return { over, props };
}

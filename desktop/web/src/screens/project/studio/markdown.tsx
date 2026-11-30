// A tiny, safe markdown renderer for the agent's replies: paragraphs, headings, bold, italic,
// inline code, code blocks, bullet and numbered lists, quotes and links. It builds React elements
// (text is never parsed as HTML), and links open only for http(s) / mailto addresses.

import type { ReactNode } from "react";

const SAFE_URL = /^(https?:\/\/|mailto:)/i;

// `code` | **bold** | __bold__ | *italic* | _italic_ | [text](url) | bare https://url
const INLINE = /(`+)([^`]+?)\1|\*\*(.+?)\*\*|__(.+?)__|(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)|(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])|\[([^\]\n]+)\]\(([^\s()]*(?:\([^\s()]*\)[^\s()]*)*)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;

function inline(text: string, key = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let i = 0;
  for (const m of text.matchAll(INLINE)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const k = `${key}.${i++}`;
    if (m[2] !== undefined) out.push(<code key={k}>{m[2]}</code>);
    else if (m[3] !== undefined || m[4] !== undefined) out.push(<strong key={k}>{inline(m[3] ?? m[4], k)}</strong>);
    else if (m[5] !== undefined || m[6] !== undefined) out.push(<em key={k}>{inline(m[5] ?? m[6], k)}</em>);
    else if (m[7] !== undefined) out.push(link(m[8], inline(m[7], k), k));
    else if (m[9] !== undefined) out.push(link(m[9], m[9], k));
    last = at + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function link(href: string, children: ReactNode, key: string): ReactNode {
  if (!SAFE_URL.test(href)) return <span key={key}>{children}</span>;
  return <a key={key} href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
}

/** Inline content with single line breaks kept. */
function lines(text: string, key: string): ReactNode[] {
  return text.split("\n").flatMap((line, i) => (i ? [<br key={`${key}br${i}`} />, ...inline(line, `${key}l${i}`)] : inline(line, `${key}l${i}`)));
}

const BULLET = /^\s*[-*+•]\s+(.*)$/;
const NUMBER = /^\s*(\d+)[.)]\s+(.*)$/;
const HEADING = /^(#{1,6})\s+(.*?)\s*#*\s*$/;
const FENCE = /^\s*(```|~~~)/;
const QUOTE = /^\s*>\s?(.*)$/;
const RULE = /^\s*([-*_])(\s*\1){2,}\s*$/;

export function Markdown({ text, className = "" }: { text: string; className?: string }) {
  const src = text.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let b = 0;
  const key = () => `b${b++}`;
  while (i < src.length) {
    const line = src[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    if (FENCE.test(line)) {
      const fence = line.trim().slice(0, 3);
      const body: string[] = [];
      i++;
      while (i < src.length && !src[i].trim().startsWith(fence)) body.push(src[i++]);
      i++; // closing fence
      blocks.push(<pre key={key()}><code>{body.join("\n")}</code></pre>);
      continue;
    }
    const h = line.match(HEADING);
    if (h) {
      blocks.push(<h4 key={key()}>{inline(h[2])}</h4>);
      i++;
      continue;
    }
    if (RULE.test(line)) {
      blocks.push(<hr key={key()} />);
      i++;
      continue;
    }
    if (BULLET.test(line) || NUMBER.test(line)) {
      const ordered = !BULLET.test(line);
      const start = ordered ? Number(line.match(NUMBER)![1]) : 1;
      const items: string[] = [];
      while (i < src.length) {
        const m = ordered ? src[i].match(NUMBER) : src[i].match(BULLET);
        if (m) items.push(ordered ? m[2] : m[1]);
        else if (src[i].trim() && /^\s{2,}/.test(src[i]) && items.length) items[items.length - 1] += "\n" + src[i].trim();
        else break;
        i++;
      }
      const k = key();
      const lis = items.map((t, j) => <li key={j}>{lines(t, `${k}.${j}`)}</li>);
      blocks.push(ordered ? <ol key={k} start={start !== 1 ? start : undefined}>{lis}</ol> : <ul key={k}>{lis}</ul>);
      continue;
    }
    if (QUOTE.test(line)) {
      const body: string[] = [];
      while (i < src.length && QUOTE.test(src[i])) body.push(src[i++].match(QUOTE)![1]);
      const k = key();
      blocks.push(<blockquote key={k}>{lines(body.join("\n"), k)}</blockquote>);
      continue;
    }
    const para: string[] = [];
    while (i < src.length && src[i].trim() && !FENCE.test(src[i]) && !HEADING.test(src[i]) && !BULLET.test(src[i]) && !NUMBER.test(src[i]) && !QUOTE.test(src[i])) {
      para.push(src[i++]);
    }
    const k = key();
    blocks.push(<p key={k}>{lines(para.join("\n"), k)}</p>);
  }
  return <div className={className ? `studio-md ${className}` : "studio-md"}>{blocks}</div>;
}

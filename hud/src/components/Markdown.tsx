import type { ReactNode } from "react";
import { linkHost } from "../linkhost";

/** Just enough Markdown for chat replies: **bold**, *italic*, `code`, links, bullet and numbered lists.
 *  Built from React elements only (never innerHTML), so a reply can't inject markup. */
function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|__[^_]+__|`[^`]+`|\*[^*\s][^*]*\*|\[[^\]]+\]\((https?:\/\/[^)\s]+)\)|https?:\/\/[^\s)]+)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    const k = `${key}-${i++}`;
    if (tok.startsWith("**") || tok.startsWith("__")) out.push(<strong key={k} className="font-semibold text-text">{tok.slice(2, -2)}</strong>);
    else if (tok.startsWith("`")) out.push(<code key={k} className="rounded-md bg-white/[0.06] px-1 font-mono text-[0.9em]">{tok.slice(1, -1)}</code>);
    else if (tok.startsWith("[")) {
      const label = tok.slice(1, tok.indexOf("]"));
      out.push(<a key={k} href={m[2]} target="_blank" rel="noopener noreferrer" className="text-glow underline decoration-glow/30 underline-offset-2">{label}</a>);
      const host = linkHost(label, m[2]);
      if (host) out.push(<span key={`${k}h`} className="text-faint"> ({host})</span>);
    } else if (tok.startsWith("http")) {
      out.push(<a key={k} href={tok} target="_blank" rel="noopener noreferrer" className="text-glow underline decoration-glow/30 underline-offset-2">{tok.replace(/^https?:\/\//, "")}</a>);
    } else out.push(<em key={k}>{tok.slice(1, -1)}</em>);
    last = m.index + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export default function Markdown({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: ReactNode[] } | null = null;
  const flush = () => {
    if (!list) return;
    const Tag = list.ordered ? "ol" : "ul";
    blocks.push(<Tag key={`l${blocks.length}`} className={`my-1 space-y-0.5 pl-5 ${list.ordered ? "list-decimal" : "list-disc"} marker:text-faint`}>{list.items}</Tag>);
    list = null;
  };
  text.split("\n").forEach((line, n) => {
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (bullet || numbered) {
      const ordered = !!numbered;
      if (list && list.ordered !== ordered) flush();
      if (!list) list = { ordered, items: [] };
      list.items.push(<li key={n}>{inline((bullet ?? numbered)![1], `i${n}`)}</li>);
      return;
    }
    flush();
    const heading = line.match(/^#{1,4}\s+(.*)$/);
    if (heading) blocks.push(<div key={n} className="mt-1 font-semibold text-text">{inline(heading[1], `h${n}`)}</div>);
    else if (line.trim() === "") blocks.push(<div key={n} className="h-2" />);
    else blocks.push(<div key={n}>{inline(line, `p${n}`)}</div>);
  });
  flush();
  return <>{blocks}</>;
}

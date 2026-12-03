import { answerSources } from "../lib";
import type { Action } from "../useBasil";
import Icon from "./Icon";

/** Where that came from: small chips under a finished answer naming what Basil used (calendar, email, a
 * remembered fact, the house, a connected tool, the web). Tap one to open the page where that data lives. */
export default function SourceChips({ actions }: { actions: Action[] }) {
  const chips = answerSources(actions);
  if (!chips.length) return null;
  return (
    <div className="not-prose mt-2 flex flex-wrap items-center gap-1.5" aria-label="Where that came from">
      <span className="text-[10.5px] uppercase tracking-[0.12em] text-faint">from</span>
      {chips.map((c) => {
        const title = c.details.length ? `${c.label}: ${c.details.join(" · ")}` : c.label;
        const body = (
          <>
            <Icon name={c.icon} size={11} className="text-glow" />
            <span>{c.label}</span>
            {c.count > 1 && <span className="text-faint">×{c.count}</span>}
          </>
        );
        const cls = "chip inline-flex items-center gap-1 py-0.5 text-[11px] text-dim hover:text-text";
        if (c.href) return <a key={c.kind + c.label} className={cls} href={c.href} target="_blank" rel="noreferrer" title={title}>{body}</a>;
        if (!c.tab) return <span key={c.kind + c.label} className={cls} title={title}>{body}</span>;
        return (
          <button key={c.kind + c.label} className={cls} title={`${title} · open ${c.tab === "Fresh start" ? "Plan" : c.tab}`}
            onClick={() => window.dispatchEvent(new CustomEvent("basil:tab", { detail: c.tab }))}>
            {body}
          </button>
        );
      })}
    </div>
  );
}

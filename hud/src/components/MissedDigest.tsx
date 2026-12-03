import { NAME } from "../brand";
import { post } from "../api";
import { useAction, useData } from "./useData";

type Digest = { since_text: string; count: number; text: string;
  groups: { key: string; title: string; items: { text: string; tab: string; held?: boolean }[] }[] };

/** "What did I miss?": everything since the user last looked, grouped and deduped. "Got it" marks it all seen. */
export default function MissedDigest({ version, onTab, onClose }: { version: number; onTab: (tab: string) => void; onClose: () => void }) {
  const { data } = useData<Digest>("/api/missed", version);
  const act = useAction();
  const done = () => void act.run(() => post("/api/missed/seen").then(onClose));
  if (!data) return <div className="deck-card mt-3 h-24 animate-pulse" />;
  return (
    <div className="relative mt-3 rounded-2xl border border-edge bg-panel/80 p-4 animate-rise" role="region" aria-label="What you missed">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">Since {data.since_text}</span>
        <button className="btn-primary ml-auto px-3 py-1 text-xs" onClick={done} disabled={act.busy}>Got it</button>
      </div>
      {data.count === 0 && <p className="mt-2 text-sm text-dim">Nothing new since {data.since_text}. Anything {NAME} notices while you're away collects here until you tap Got it.</p>}
      <div className="mt-2 space-y-3">
        {data.groups.map((g) => (
          <div key={g.key}>
            <div className="text-[11.5px] text-faint">{g.title} · {g.items.length}</div>
            <ul className="mt-1 space-y-1">
              {g.items.slice(0, 5).map((i, n) => (
                <li key={n}>
                  <button className="text-left text-[13.5px] leading-snug hover:text-glow" onClick={() => onTab(i.tab)}>
                    {i.text}{i.held ? <span className="ml-1.5 text-[11px] text-faint">held</span> : null}
                  </button>
                </li>
              ))}
              {g.items.length > 5 && <li className="text-[12px] text-faint">+{g.items.length - 5} more</li>}
            </ul>
          </div>
        ))}
      </div>
      {act.error && <p className="mt-2 text-xs text-warn">{act.error}</p>}
    </div>
  );
}

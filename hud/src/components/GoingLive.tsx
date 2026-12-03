import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { Card, TileHead } from "./Tile";
import { useAction, useData } from "./useData";

type Step = { id: string; title: string; status: "done" | "todo" | "warn" | "info"; detail: string; how: string };
type Checklist = { steps: Step[]; census?: Step[]; done: number; total: number; ha_reachable: boolean };

const DOT: Record<Step["status"], string> = {
  done: "bg-glow text-ink",
  todo: "border border-edge-strong text-faint",
  warn: "bg-warn text-ink",
  info: "border border-edge-strong text-faint",
};

/** What's left before Basil runs the real house (Home Assistant at Maple Ave), checked live. */
export default function GoingLive({ basil }: { basil: Basil }) {
  const list = useData<Checklist>("/api/setup", basil.version);
  const act = useAction();
  const [draft, setDraft] = useState<{ path: string; draft: Record<string, unknown> } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const data = list.data;
  const pct = data ? Math.round((data.done / data.total) * 100) : 0;

  return (
    <Card className="p-4">
      <TileHead icon="home" hue="amber" title="Going live">
        <span className="text-xs text-dim">{data ? `${data.done} of ${data.total}` : "checking…"}</span>
        <button className="btn-ghost px-2" title="Check again" onClick={() => void list.reload()}><Icon name="activity" size={15} /></button>
      </TileHead>
      <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-raised">
        <div className="h-full rounded-full bg-glow transition-all duration-500" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-2 text-xs text-faint">Each step to the real house, checked live.</p>

      <ol className="mt-4 space-y-1">
        {[...(data?.steps ?? []), ...(data?.census ?? [])].map((s, i) => (
          <li key={s.id}>
            <button className="flex w-full items-start gap-3 rounded-xl px-2 py-2 text-left transition-colors hover:bg-raised/60"
              onClick={() => setOpen(open === s.id ? null : s.id)} aria-expanded={open === s.id}>
              <span className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ${DOT[s.status]}`}>
                {s.status === "done" ? "✓" : s.status === "warn" ? "!" : s.status === "info" ? "·" : i + 1}
              </span>
              <span className="min-w-0 flex-1">
                <span className={`block text-sm ${s.status === "done" ? "text-dim" : "text-text"}`}>{s.title}</span>
                <span className={`block truncate text-xs ${s.status === "warn" ? "text-warn" : "text-faint"}`}>{s.detail}</span>
              </span>
              {s.how && <Icon name="chevron" size={14} className={`mt-1 text-faint transition-transform ${open === s.id ? "rotate-90" : ""}`} />}
            </button>
            {open === s.id && s.how && <p className="mb-2 ml-10 mr-2 text-xs leading-relaxed text-dim">{s.how}</p>}
          </li>
        ))}
      </ol>

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-edge pt-3">
        <button className="btn" disabled={!data?.ha_reachable || act.busy}
          title={data?.ha_reachable ? `Guess ${NAME}'s device map from Home Assistant` : "Needs Home Assistant reachable first"}
          onClick={() => void act.run(async () => setDraft(await post("/api/setup/draft-entity-map")))}>
          <Icon name="spark" size={14} /> Draft the device map
        </button>
        <span className="text-xs text-faint">Saves a draft for you to check; it never replaces your map.</span>
      </div>
      {draft && (
        <pre className="mt-3 max-h-64 overflow-auto rounded-xl border border-edge bg-ink p-3 text-[11px] text-dim">
          {`Saved to ${draft.path}\n\n${JSON.stringify(draft.draft, null, 2)}`}
        </pre>
      )}
      {act.error && <p className="mt-2 text-xs text-bad">{act.error}</p>}
    </Card>
  );
}

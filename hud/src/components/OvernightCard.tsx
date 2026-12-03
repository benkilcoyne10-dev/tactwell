import { NAME, CHAT_LABEL } from "../brand";
import { useState } from "react";
import { post } from "../api";
import { DEBRIEF_EVENT } from "../debrief";
import FlagSwitch from "./FlagSwitch";
import Icon from "./Icon";
import { useData } from "./useData";

type Run = { at: string; name: string; id: string; result: "shipped" | "partial"; summary: string; try: string;
  area?: string; starred?: boolean };
type Overnight = { items: Run[]; waiting?: { name: string; id: string }[]; latest: string; areas?: { area: string; count: number }[] };

const PICKS = 3;
const PER_GROUP = 8;

function Row({ r, onTab }: { r: Run; onTab: (tab: string) => void }) {
  return (
    <li className="flex items-start gap-3">
      <div className="min-w-0 flex-1">
        <div className="text-[14px] font-medium leading-snug">{r.name.replace(/^"|"$/g, "")}
          {r.result === "partial" && <span className="ml-2 text-[11px] text-warn">in progress</span>}</div>
        {r.summary && <p className="mt-0.5 line-clamp-2 text-[12.5px] leading-snug text-dim">{r.summary}</p>}
      </div>
      <button className="chip shrink-0 py-1 text-[12px] hover:brightness-125" onClick={() => onTab(r.try)}>Try it</button>
      <FlagSwitch id={r.id} />
    </li>
  );
}

/** New since last night: The user's starred picks first, then the rest of the night grouped by area (Today, Voice,
 *  House, Health, Plan, Inbox, Systems) with a count each, every group a tap away. Dismissed until the next run. */
export default function OvernightCard({ version, onTab }: { version: number; onTab: (tab: string) => void }) {
  const { data, reload } = useData<Overnight>("/api/overnight", version, 10 * 60000);
  const [open, setOpen] = useState<string | null>(null);
  const items = data?.items ?? [];
  const waiting = data?.waiting ?? [];
  if (!items.length) return null;
  const dismiss = () => void post("/api/overnight/dismiss", { through: data!.latest }).then(() => reload());
  const starred = items.filter((i) => i.starred);
  const picks = (starred.length ? starred : items).slice(0, PICKS);
  const picked = new Set(picks.map((p) => p.id));
  const rest = items.filter((i) => !picked.has(i.id));
  const areas = (data?.areas ?? []).map((a) => ({ ...a, items: rest.filter((i) => (i.area ?? "Today") === a.area) }))
    .filter((a) => a.items.length);
  return (
    <div className="deck-card relative overflow-hidden p-5 xl:col-span-2">
      <div className="relative flex items-center gap-2">
        <span className="deck-eyebrow flex min-w-0 items-center gap-1.5 text-glow">
          <Icon name="spark" size={12} className="shrink-0" />
          <span className="truncate">New since last night</span><span className="shrink-0">· {items.length}</span>
        </span>
        <button className="chip ml-auto shrink-0 whitespace-nowrap py-0.5 text-[12px] hover:brightness-125"
          onClick={() => window.dispatchEvent(new Event(DEBRIEF_EVENT))}
          title={`${NAME} walks you through the night's highlights`}>Debrief</button>
        <button className="shrink-0 whitespace-nowrap text-xs text-faint hover:text-text" onClick={dismiss}
          title="Hide until the next overnight run">Got it</button>
      </div>
      <ul className="relative mt-3 space-y-2.5">
        {picks.map((r) => <Row key={r.at + r.id} r={r} onTab={onTab} />)}
      </ul>
      {areas.length > 0 && (
        <div className="relative mt-3 border-t border-white/[0.06] pt-2">
          {areas.map((a) => (
            <div key={a.area}>
              <button className="flex w-full items-center gap-2 py-1.5 text-left text-[13px] text-dim hover:text-text"
                aria-expanded={open === a.area} onClick={() => setOpen(open === a.area ? null : a.area)}>
                <span>{a.area}</span>
                <span className="font-mono text-[11px] text-faint">{a.items.length}</span>
                <Icon name="chevron" size={13} className={`ml-auto text-faint transition-transform ${open === a.area ? "rotate-90" : ""}`} />
              </button>
              {open === a.area && (
                <ul className="mb-2 space-y-2.5 pl-1 animate-rise">
                  {a.items.slice(0, PER_GROUP).map((r) => <Row key={r.at + r.id} r={r} onTab={onTab} />)}
                  {a.items.length > PER_GROUP && (
                    <li><button className="text-[12px] text-faint hover:text-dim" onClick={() => onTab("Roadmap")}>
                      +{a.items.length - PER_GROUP} more in {CHAT_LABEL} → Roadmap</button></li>
                  )}
                </ul>
              )}
            </div>
          ))}
        </div>
      )}
      {waiting.length > 0 && (
        // items a run couldn't start because they need the user (hardware, a sign-in, a choice): one quiet line
        <button className="relative mt-2 text-left text-[12px] text-faint hover:text-dim" onClick={() => onTab("Roadmap")}
          title={waiting.map((w) => w.name).join(", ")}>
          {waiting.length} {waiting.length === 1 ? "item waits" : "items wait"} on you: {waiting.slice(0, 3).map((w) => w.name).join(", ")}
          {waiting.length > 3 ? ` and ${waiting.length - 3} more` : ""}
        </button>
      )}
    </div>
  );
}

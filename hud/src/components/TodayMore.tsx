import { NAME } from "../brand";
import { houseHeadline } from "../truth";
import { lazy, Suspense, useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import CardBoundary from "./CardBoundary";
import CouldntLoad from "./CouldntLoad";
import Icon from "./Icon";
import Sheet from "./Sheet";
import RoomsStrip from "./RoomsStrip";
import { ProposalRow, type Item as InboxItem } from "./InboxActions";
import Sparkline, { useTrends } from "./Sparkline";
import { Card, TileHead } from "./Tile";
import { useData } from "./useData";
import { openSection } from "./Sections";
import { cleanSender, type Ev, type TodayFeed } from "./Today";
import { dueLabel } from "../reviewToday";
import { hm } from "../clock";
import { eventTitle, placeName } from "../lib";

/* Today's below-the-fold tiles, in their own chunk: they mount only when scrolled near (NearView), so the phone's
   first paint doesn't pay for them (scripts/bundle_budget.py). */

/** Cards of features that are off by default, by the name the server lists in /api/flags "cards". */
const EXTRA = {
  automations: lazy(() => import("./AutomationsCard")),
  bill_check: lazy(() => import("./BillCheckCard")),
  docs_in: lazy(() => import("./DocsInCard")),
  senses: lazy(() => import("./SensesCard")),
};

export function ExtraCards({ cards, version }: { cards: string[]; version: number }) {
  return (Object.keys(EXTRA) as (keyof typeof EXTRA)[]).filter((k) => cards.includes(k)).map((k) => {
    const Card = EXTRA[k];
    return <CardBoundary key={k} name={k}><Suspense fallback={null}><Card version={version} /></Suspense></CardBoundary>;
  });
}

export function InboxSheet({ msgId, onClose, version }: { msgId: string | null; onClose: () => void; version: number }) {
  const inbox = useData<{ can_send: boolean; pending: InboxItem[]; recent: InboxItem[] }>("/api/inbox", version);
  const item = inbox.data && msgId ? [...inbox.data.pending, ...inbox.data.recent].find((i) => i.msg_id === msgId) : undefined;
  return (
    <Sheet open={!!msgId} onClose={onClose} eyebrow={item ? `From ${cleanSender(item.sender)}${item.who ? ` · ${item.who}` : ""}` : "Inbox"} title={item?.subject ?? (inbox.data ? "Not in the inbox now" : inbox.error ? "Inbox" : "Loading…")}>
      {!inbox.data && inbox.error && <CouldntLoad what="this email" retry={() => void inbox.reload()} />}
      {item && (
        <>
          <p className="text-[13.5px] leading-relaxed text-dim">{item.summary}</p>
          <div className="mt-4 flex flex-col gap-2">
            {item.proposals.map((p) => (
              <ProposalRow key={p.id} item={item} p={p} canSend={!!inbox.data?.can_send}
                onDone={() => { void inbox.reload(); }} />
            ))}
          </div>
          {item.proposals.every((p) => p.status !== "pending") && <p className="mt-3 text-xs text-glow">All handled.</p>}
        </>
      )}
    </Sheet>
  );
}

export function NeedsYou({ feed, onOpen, version, onChange }: { feed: TodayFeed; onOpen: (tab: string) => void; version: number;
  onChange: () => void }) {
  const [msg, setMsg] = useState<string | null>(null);
  const trends = useTrends(version);
  const rows: { icon: string; hue: string; title: string; sub: string; tab: string; msgId?: string }[] = [];
  for (const i of feed.inbox.top) rows.push({ icon: "send", hue: "amber", title: cleanSender(i.from) + (i.who ? ` · ${i.who}` : ""), sub: i.summary, tab: "Inbox", msgId: i.msg_id });
  for (const t of feed.tasks_waiting) rows.push({ icon: "tasks", hue: "sky", title: t.title, sub: `${t.question} (default: ${t.default_answer})`, tab: "Open loops" });
  // overdue loops live in "Right now" (with a one-tap Done), so they aren't listed twice
  for (const r of feed.reminders) rows.push({ icon: "moon", hue: "violet", title: r.text, sub: dueLabel(r.due, new Date()), tab: "Open loops" });
  const total = feed.inbox.proposals + feed.tasks_waiting.length;
  if (rows.length === 0) return null; // nothing waiting: no empty card taking up the screen
  return (
    <Card className="p-5">
      <TileHead icon="bell" hue="amber" title="Needs you">
        {total > 0 && <span className="chip chip-glow">{total}</span>}
        {/* how many emails needed action each of the last 7 days */}
        <Sparkline values={trends?.inbox} label="Emails needing action per day" />
      </TileHead>
      {/* overwhelm mode on demand: Today collapses to the single next thing for the rest of the day */}
      {(feed.overwhelm?.needs ?? 0) > 1 && (
        <button className="mt-2 text-[12px] text-faint hover:text-glow" title="Show only the single next thing today"
          onClick={async () => { await post("/api/today/overwhelm", { mode: "on" }); onChange(); }}>One at a time</button>
      )}
      <ul className="mt-2 flex flex-col">
        {rows.slice(0, 6).map((r, n) => (
          <li key={n}>
            <button onClick={() => (r.msgId ? setMsg(r.msgId) : onOpen(r.tab))}
              className="group flex w-full items-center gap-3 rounded-xl px-1 py-2 text-left transition-colors hover:bg-white/[0.03]">
              <span className={`icon-tile hue-${r.hue}`}><Icon name={r.icon} size={15} /></span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[14.5px] font-medium">{r.title}</span>
                <span className="line-clamp-1 text-[12.5px] leading-snug text-dim">{r.sub}</span>
              </span>
              <Icon name="chevron" size={14} className="shrink-0 text-faint" />
            </button>
          </li>
        ))}
      </ul>
      {feed.inbox.count > 3 && (
        <button className="mt-1 px-1 text-[13px] text-glow" onClick={() => onOpen("Inbox")}>+{feed.inbox.count - 3} more from your inbox</button>
      )}
      <InboxSheet msgId={msg} onClose={() => setMsg(null)} version={version} />
    </Card>
  );
}

type HabitLite = { key: string; name: string; icon: string; done_today: boolean; streak: number };

/** The dock: today's habits as round one-tap toggles (Apple Fitness / Streaks), the house in one line, and what
 *  Basil wants to know. */
export function Dock({ basil, onTab }: { basil: Basil; onTab: (tab: string) => void }) {
  const habits = useData<{ today: string; habits: HabitLite[] }>("/api/habits", basil.version);
  const mind = useData<{ question: { question: string } | null }>("/api/mind", basil.version);
  const h = basil.state?.house;
  const doors = h ? houseHeadline(h) : null;
  const lights = h ? Object.values(h.rooms).filter((r) => r.light.on).length : 0;
  const sim = basil.state?.hardware !== "live";  // the simulator, or no house yet: nothing to show as real
  const list = habits.data?.habits ?? [];
  const done = list.filter((x) => x.done_today).length;
  return (
    <Card className="flex flex-col gap-5 p-5">
      <div>
        <TileHead icon="activity" hue="rose" title="Habits">
          {list.length > 0 && <span className="num text-[13px] text-dim">{done}/{list.length}</span>}
          <button className="text-[12.5px] text-faint hover:text-text" onClick={() => onTab("Fresh start")}>History</button>
        </TileHead>
        <div className="mt-3.5 flex flex-wrap gap-x-2 gap-y-3">
          {list.map((x) => (
            <button key={x.key} aria-pressed={x.done_today} title={x.streak > 1 ? `${x.streak}-day streak` : undefined}
              className="press flex w-[68px] flex-col items-center gap-1.5"
              onClick={async () => { await post(`/api/habits/${x.key}`, { done: !x.done_today }); await habits.reload(); }}>
              <span className={`relative grid h-12 w-12 place-items-center rounded-full transition-colors duration-150 ${x.done_today ? "bg-glow text-on-accent" : "bg-white/[0.06] text-dim ring-1 ring-white/[0.08]"}`}>
                {x.done_today ? <span className="text-[19px] font-semibold leading-none">✓</span> : <Icon name={x.icon} size={19} />}
                {x.streak > 1 && <span className="num absolute -right-1 -top-1 rounded-full bg-raised px-1.5 text-[10.5px] text-warm ring-1 ring-white/[0.08]">{x.streak}</span>}
              </span>
              <span className="w-full truncate text-center text-[11.5px] text-dim">{x.name}</span>
            </button>
          ))}
        </div>
      </div>
      {/* The simulator's rooms aren't your house: Today shows nothing for them (the Home page explains). */}
      {!sim && (
        <div>
          <TileHead icon="home" hue="amber" title="House">
            <span className={`text-[12.5px] ${doors?.warn ? "text-warn" : "text-dim"}`}>
              {doors ? doors.text : "No lock readings"} · {lights ? `${lights} lights on` : "lights off"}
            </span>
          </TileHead>
          <div className="mt-3"><RoomsStrip basil={basil} onMap={() => onTab("Home")} /></div>
        </div>
      )}
      {mind.data?.question && (
        // one accent per screen (DESIGN.md): Basil's question is a violet idea tile, not a second accent
        <button className="flex items-start gap-3 rounded-2xl bg-white/[0.03] p-3 text-left transition-colors hover:bg-white/[0.05]"
          onClick={() => { openSection("Basil", "learning"); onTab("Basil"); }}>
          <span className="icon-tile icon-tile-sm hue-violet"><Icon name="memory" size={14} /></span>
          <span className="text-[13.5px] leading-snug"><span className="text-dim">{NAME} wonders: </span>{mind.data.question.question}</span>
        </button>
      )}
    </Card>
  );
}

/** One calendar event, opened from the timeline (here so Today's first chunk stays small). */
export function EventSheet({ ev, onClose }: { ev: Ev | null; onClose: () => void }) {
  if (!ev) return null;
  const s = new Date(ev.start), e = new Date(ev.end);
  const when = ev.all_day ? s.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })
    : `${s.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" })} · ${hm(s)} to ${hm(e)}`;
  return (
    <Sheet open onClose={onClose} eyebrow="Calendar" title={eventTitle(ev.title)}>
      <div className="flex flex-col gap-2.5 text-[13.5px]">
        <div className="flex items-center gap-2.5 text-dim"><Icon name="calendar" size={15} className="text-glow" /> {when}</div>
        {ev.location && (
          <a className="flex items-center gap-2.5 text-dim hover:text-text" target="_blank" rel="noreferrer"
            href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(ev.location)}`}>
            {/* the full address only goes to Maps; the screen shows the place */}
            <Icon name="pin" size={15} className="text-glow" /> {placeName(ev.location) || "Open in Maps"}
          </a>
        )}
        {ev.attendees && ev.attendees.length > 0 && <div className="text-[12px] text-faint">{ev.attendees.length} invited</div>}
        {ev.description && <p className="whitespace-pre-wrap rounded-2xl bg-white/[0.03] p-3 text-[12.5px] leading-relaxed text-dim">{ev.description}</p>}
      </div>
    </Sheet>
  );
}

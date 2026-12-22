import { transit } from "../motion";
import { NAME } from "../brand";
import { hm, wd, wdl } from "../clock";
import { Suspense, lazy, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { STATION, type Basil } from "../useBasil";
import { countdown, eventTitle, stationLabel, type OrbMode } from "../lib";
import { CALENDAR_UNREAD, houseHeadline, unlockedDoors } from "../truth";
import { appBridge, captionLine, inAppStation, PANEL_IDLE_MS, upNext, type UpNext } from "../station";
import { EMPTY } from "../empty";
import Icon from "./Icon";
import Orb, { AppMark } from "./Orb";
import SpokenLayer from "./SpokenLayer";
import HudRings from "./HudRings";
import { useData } from "./useData";
import ActivityTicker from "./ActivityTicker";
import AttentionQueue, { type AttentionItem } from "./AttentionQueue";
import DayRing from "./DayRing";
import Markdown from "./Markdown";
import { VitalsStrip, type Trends } from "./Sparkline";
import FocusRing from "./FocusRing";
import type { FocusState } from "./RadialMenu";

import ScanPanel from "./ScanPanel";
import Reel from "./Reel";
import { deckMissions } from "../wall";
import { daysLeftLabel, ringLabel, type Mission } from "../missions";

const NowPlaying = lazy(() => import("./NowPlaying"));
const SpokenCard = lazy(() => import("./SpokenCard"));

export type Ev = { id: string; title: string; start: string; end: string; location?: string; all_day?: boolean };
export type Feed = {
  calendar: { events: Ev[]; provider?: string | null };
  calendar_error?: string;
  fresh: { next: { title: string; first_action: string } | null } | null;
  inbox: { proposals: number };
  tasks_waiting: unknown[];
  heads_up?: { key: string; icon: string; text: string; tone?: string; urgent?: boolean }[];
  arriving?: { id: string; label: string; when: string; tone: string }[];
};
export type Weather = {
  available: boolean;
  now?: { temp_f: number; feels_f: number; label: string; icon: string };
  days?: { date: string; high_f: number; low_f: number; precip_pct: number | null; icon: string; label: string;
    sunrise: string; sunset: string }[];
};

export const fmtTime = (d: Date) => hm(d);

/** On the wall display, a focus block is a big shrinking ring with the time left, readable across the room. */
export function WallFocus({ basil }: { basil: Basil }) {
  const { data, reload } = useData<FocusState>("/api/focus", basil.version, 60000);
  if (!data?.active || !data.start || !data.until) return null;
  return (
    <div className="flex items-center gap-5">
      <FocusRing start={data.start} until={data.until} size={96} stroke={7} onDone={() => void reload()} />
      <div>
        <div className="deck-eyebrow">Focus{data.label ? ` · ${data.label}` : ""}</div>
        <div className="mt-1 font-mono text-[44px] leading-none tabular-nums"><FocusClock until={data.until} start={data.start} /></div>
        <div className="mt-1 text-sm text-faint">Non-urgent notices wait until it ends</div>
      </div>
    </div>
  );
}

function FocusClock({ start, until }: { start: string; until: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const id = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(id); }, []);
  return <>{countdown(start, until, now).label}</>;
}

export function Clock({ now, night }: { now: Date; night: boolean }) {
  const hm = fmtTime(now).replace(/\s?[AP]M$/i, "");
  const ampm = now.getHours() < 12 ? "AM" : "PM";
  return (
    <div className={night ? "text-night/60" : ""}>
      <div data-clock className="deck-display text-[clamp(80px,min(14vw,22vh),196px)] leading-[0.85] tracking-[-0.04em]">
        {hm}<span className="ml-3 align-top text-[0.2em] font-medium tracking-normal opacity-60">{ampm}</span>
      </div>
      <div className={`mt-3 text-[clamp(16px,1.8vw,24px)] ${night ? "opacity-60" : "text-dim"}`}>
        {now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}
      </div>
    </div>
  );
}

export function WeatherPanel({ w, className = "mt-10" }: { w: Weather; className?: string }) {
  if (!w.available || !w.now) return null;
  return (
    <div className={className}>
      <div className="flex items-center gap-4">
        <Icon name={w.now.icon} size={48} className="text-warm" />
        <div>
          <div className="deck-display text-[56px] leading-none">{Math.round(w.now.temp_f)}°</div>
          <div className="text-[15px] text-dim">{w.now.label} · feels {Math.round(w.now.feels_f)}°</div>
        </div>
      </div>
      <div className="mt-6 grid max-w-[520px] grid-cols-4 gap-2">
        {(w.days ?? []).slice(0, 4).map((d, i) => (
          <div key={d.date} className="flex flex-col items-center gap-1.5 rounded-2xl border border-white/[0.06] bg-white/[0.03] px-2 py-3 backdrop-blur">
            <span className="text-[12px] font-semibold text-faint">
              {i === 0 ? "Today" : wd(d.date + "T12:00")}
            </span>
            <Icon name={d.icon} size={22} className="text-dim" />
            <span className="text-[15px]">{Math.round(d.high_f)}° <span className="text-faint">{Math.round(d.low_f)}°</span></span>
            {(d.precip_pct ?? 0) >= 30 && <span className="text-[14px] text-sky">{d.precip_pct}%</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

export function Agenda({ events, now, unread = false }: { events: Ev[]; now: Date; unread?: boolean }) {
  const groups = useMemo(() => {
    const out: [string, Ev[]][] = [];
    const today = new Date(now); today.setHours(0, 0, 0, 0);
    for (const e of events) {
      const d = new Date(e.start); d.setHours(0, 0, 0, 0);
      const diff = Math.round((d.getTime() - today.getTime()) / 86400000);
      const label = diff <= 0 ? "Today" : diff === 1 ? "Tomorrow" : wdl(e.start);
      const g = out.find(([l]) => l === label);
      if (g) g[1].push(e); else out.push([label, [e]]);
    }
    return out.slice(0, 2);
  }, [events, now]);
  if (!groups.length) return <p className="text-lg text-dim">{unread ? CALENDAR_UNREAD : EMPTY.ambientCalendar()}</p>;
  return (
    <div className="flex flex-col gap-6">
      {groups.map(([label, evs]) => (
        <div key={label}>
          <div className="mb-2 text-[13px] font-semibold text-faint">{label}</div>
          <ul className="flex flex-col gap-2.5">
            {evs.slice(0, 5).map((e) => {
              const s = new Date(e.start), en = new Date(e.end);
              const live = !e.all_day && s <= now && now < en;
              return (
                <li key={e.id + e.start} className={`flex items-baseline gap-4 ${live ? "text-glow" : ""}`}>
                  <span className="w-[86px] shrink-0 text-right font-mono text-[15px] text-dim">{e.all_day ? "all day" : fmtTime(s)}</span>
                  <span className="min-w-0 text-[20px] leading-snug">{eventTitle(e.title)}</span>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** The house in one chip, only from a live house; `alert` keeps it quiet unless something is open. */
export function HouseChip({ basil, alert }: { basil: Basil; alert?: boolean }) {
  const h = basil.state?.house;
  if (!h || basil.state?.hardware !== "live") return null;
  if (!basil.connected) return null; // out of reach: the last reading isn't news
  const open = unlockedDoors(h).length > 0 || h.garage.open === true;
  if (alert && !open) return null;
  if (!open && !Object.keys(h.locks).length) return null; // no locks mapped: nothing to call secure
  const said = houseHeadline(h);
  return (
    <span className={`chip px-4 py-2 text-[14px] ${said.warn ? "chip-warn" : ""}`}>
      <Icon name="shield" size={15} /> {said.text === "All secure" ? "House secure" : said.text}
    </span>
  );
}

export function ArrivingChips({ items }: { items: Feed["arriving"] }) {
  return (items ?? []).slice(0, 3).map((p) => (
    <span key={p.id} className={`chip px-4 py-2 text-[14px] ${p.tone === "warn" ? "chip-warn" : p.tone === "done" ? "text-glow" : ""}`}>
      <Icon name="package" size={15} /> {p.label} · {p.when}
    </span>
  ));
}

// status colours only: --color-glow follows the daylight (coral at dawn), so "on track" uses --color-good
const MISSION_TONE: Record<string, string> = { at_risk: "text-bad", behind: "text-warn", on_track: "text-good" };

/** Mission Control on the wall: each open mission as one big number and its status, readable across the room. */
function MissionRow({ version }: { version: number }) {
  const { data } = useData<{ missions: Mission[] }>("/api/missions", version, 300000);
  return (
    <ul className="grid grid-cols-2 gap-3 empty:hidden lg:flex" aria-label="Missions">
      {deckMissions(data?.missions).map((m) => (
        <li key={m.id} className="deck-card min-w-0 flex-1 px-4 py-3">
          <div className="flex items-baseline justify-between gap-2">
            <span className="num text-[28px] leading-none">{ringLabel(m)}</span>
            <span className={`truncate text-[14px] ${MISSION_TONE[m.status] ?? "text-faint"}`}>{m.status_label}</span>
          </div>
          <div className="mt-2 truncate text-[17px]">{m.name}</div>
          <div className="truncate text-[14px] text-faint [@media(max-height:719px)]:hidden">{m.days_left == null ? m.unit : daysLeftLabel(m.days_left)}</div>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ the station's home (a wall tablet)

type Panel = "today" | "music" | "ask" | "scan" | null;
type Brief = { text: string; minutesLeft: number } | null;

/** What the Basil app says it's doing ("Listening…", "Thinking…", "Speaking…") as the orb's state. */
function appOrb(status: string): OrbMode | null {
  if (/^(Listening…|Go ahead)/.test(status)) return "listening";
  if (/^Thinking/.test(status)) return "thinking";
  if (/^Speaking/.test(status)) return "speaking";
  return null;
}

/** A wall tablet's home ("crowded home screen", "it can only listen or speak"): the time, the
 *  weather and the one thing up next, readable across the room; Basil's words in their own band, never over
 *  anything; and a dock of big touch targets: Today, Music, Basil's orb (talk, or stop him talking), Ask (type),
 *  and the whole of Basil. Everything else lives one tap away in a panel that closes itself when left alone. */
export default function StationHome({ basil, now, shift, feed, weather, brief, greet, trends, mindQuestion, onOpenBasil }: {
  basil: Basil; now: Date; shift: { x: number; y: number }; feed: Feed | null; weather: Weather | null; brief: Brief;
  greet: string; trends: Trends | null | undefined; mindQuestion: boolean; onOpenBasil: () => void;
}) {
  const [panel, setPanel] = useState<Panel>(null);
  const close = useCallback(() => setPanel(null), []);
  const inApp = useMemo(() => typeof navigator !== "undefined" && inAppStation(navigator.userAgent), []);
  const app = useMemo(() => appBridge(), []);
  const [appStatus, setAppStatus] = useState("");
  useEffect(() => {
    if (!app) return;
    const read = () => { try { setAppStatus(app.status()); } catch { /* the app is restarting */ } };
    read();
    const id = window.setInterval(read, 700);
    return () => window.clearInterval(id);
  }, [app]);
  const [tipAt, setTipAt] = useState(0);
  const attention = useData<{ items: AttentionItem[] }>("/api/attention", basil.version, 60000);
  const focus = useData<FocusState>("/api/focus", basil.version, 60000);

  const state: OrbMode = appOrb(appStatus) ?? basil.orb;
  const needs = (attention.data?.items ?? []).filter((i) => i.kind !== "package");
  const next = upNext(feed?.calendar.events ?? [], now.getTime());
  const last = useMemo(() => [...basil.messages].reverse().find((m) => m.role === "basil" && m.text), [basil.messages]);
  const line = captionLine(basil.caption, last, now.getTime());
  // an urgent heads-up about the event already in Up next is said once, by the card
  const urgent = (feed?.heads_up ?? []).filter((x) => x.urgent && !(next && x.text.includes(eventTitle(next.title))));
  const waiting = (feed?.inbox.proposals ?? 0) + (feed?.tasks_waiting.length ?? 0);
  const tip = tipAt > 0 && now.getTime() - tipAt < 6000;
  const w = weather?.available && weather.now ? weather : null;
  const today = w?.days?.[0];
  const focusOn = !!(focus.data?.active && focus.data.start && focus.data.until);
  const listeningNote = app ? (appStatus || `Listening for “Hey ${NAME}”`) : inApp ? `say “Hey ${NAME}”`
    : basil.micOpen ? `listening for “${NAME}”` : "tap once to wake the mic";

  const talk = () => {
    if (basil.speaking) { basil.stopSpeaking(); return; }
    if (app) { app.talk(); return; }
    setTipAt(Date.now());
  };

  return (
    <>
      <div className="relative flex min-h-full flex-col gap-4 p-[clamp(18px,3vw,44px)] transition-transform duration-[2000ms] lg:h-full"
        style={{ transform: `translate(${shift.x}px, ${shift.y}px)` }}>
        <div className="flex items-center justify-end gap-2 text-[16px] text-faint">
          {/* in the app, the top-left 72 px is the hidden hold-to-leave corner: start clear of it */}
          <button className={`chip press mr-auto px-4 py-2 text-[15px] text-dim ${inApp ? "ml-[calc(80px-clamp(18px,3vw,44px))]" : ""}`} onClick={() => setPanel("scan")}>
            <Icon name="vision" size={15} /> Scan mail
          </button>
          <span className={`dot ${!basil.connected ? "bg-warn" : state === "listening" ? "bg-bad" : "bg-glow/70"}`} />
          {stationLabel(STATION)} station · {basil.connected ? listeningNote : `can't reach ${NAME}`}
        </div>

        <div className="grid min-h-0 flex-1 content-center items-center gap-[clamp(20px,4vw,64px)] lg:grid-cols-[1.1fr_1fr]">
          <div className="min-w-0">
            {greet && <div className="mb-2 text-[clamp(18px,2vw,28px)] text-glow animate-rise motion-reduce:animate-none" aria-live="polite">{greet}</div>}
            <Clock now={now} night={false} />
            {w?.now && (
              <div className="mt-7 flex items-center gap-4">
                <Icon name={w.now.icon} size={44} className="text-warm" />
                <span className="num text-[52px] leading-none">{Math.round(w.now.temp_f)}°</span>
                <span className="text-[21px] leading-snug text-dim">
                  {w.now.label}<br />
                  {today ? `High ${Math.round(today.high_f)}° · low ${Math.round(today.low_f)}°` : `Feels ${Math.round(w.now.feels_f)}°`}
                </span>
              </div>
            )}
          </div>

          <div className="flex min-w-0 flex-col gap-4">
            {focusOn ? <div className="deck-card p-6"><WallFocus basil={basil} /></div>
              : brief ? <BriefCard brief={brief} onOpen={() => setPanel("today")} />
              : now.getHours() >= 20 && !next?.live && !next?.chip.endsWith("min")
                // the evening reel takes the card unless something is on or about to start
                ? <Reel version={basil.version} fallback={<UpNextCard next={next} unread={!!feed?.calendar_error} onOpen={() => setPanel("today")} />} />
              : <UpNextCard next={next} unread={!!feed?.calendar_error} onOpen={() => setPanel("today")} />}
              <div className="flex flex-wrap items-center gap-2.5 empty:hidden">
                <HouseChip basil={basil} alert />
                {needs.length > 0 && (
                  <button className="chip chip-warn press px-4 py-2 text-[17px]" onClick={() => setPanel("today")}>
                    <span className="dot bg-warn" /> {needs.length === 1 ? "1 thing needs you" : `${needs.length} things need you`}
                  </button>
                )}
                {urgent.map((x) => (
                  <span key={x.key} className="chip chip-warn px-4 py-2 text-[17px]"><Icon name={x.icon} size={15} /> {x.text}</span>
                ))}
                {waiting > 0 && (
                  <button className="chip chip-glow press px-4 py-2 text-[17px]" onClick={() => setPanel("today")}>
                    <Icon name="send" size={15} /> {waiting} waiting for your yes
                  </button>
                )}
              </div>
            <button className="press text-left empty:hidden" aria-label="Music" onClick={() => setPanel("music")}>
              <Suspense fallback={null}><NowPlaying version={basil.version} wall /></Suspense>
            </button>
          </div>
        </div>

        <MissionRow version={basil.version} />

        {/* Basil's words get their own band above the dock, so they never land on top of anything */}
        <div className="flex min-h-[64px] items-center justify-center gap-4 px-2 text-center">
          {!tip && state === "speaking" && <Suspense fallback={null}><SpokenCard last={last} now={now.getTime()} simulated={basil.state?.hardware === "simulator"} /></Suspense>}
          {tip ? (
            <p className="max-w-3xl text-[18px] text-dim animate-rise motion-reduce:animate-none" aria-live="polite">
              {inApp ? `Say “Hey ${NAME}”, wait for the tone, then talk. Or tap Ask to type.` : `Say “${NAME}, …” to talk, or tap Ask to type.`}
            </p>
          ) : line ? (
            <button className="max-w-4xl" onClick={() => setPanel("ask")} aria-label="Show the conversation">
              <p key={line} className={`line-clamp-2 leading-snug animate-rise motion-reduce:animate-none ${basil.caption ? "text-[28px] text-text" : "text-[22px] text-dim"}`}>
                {basil.caption ? line : `“${line}”`}
              </p>
            </button>
          ) : <ActivityTicker basil={basil} className="text-[14px]" />}
        </div>

        <nav className="mx-auto grid w-full max-w-[980px] grid-cols-5 items-center gap-2 sm:gap-3" aria-label={`${stationLabel(STATION)} station`}>
          <DockButton icon="calendar" label="Today" onClick={() => setPanel("today")} />
          <DockButton icon="music" label="Music" onClick={() => setPanel("music")} />
          <button className="press mx-auto grid h-[84px] w-[84px] place-items-center rounded-full" onClick={talk}
            aria-label={basil.speaking ? `Stop ${NAME} talking` : app ? `Talk to ${NAME}` : `How to talk to ${NAME}`}>
            <HudRings state={state} size={84}>
              <Orb state={state} level={basil.micLevel} speech={basil.speechLevel} tools={basil.tools} size={46} />
            </HudRings>
          </button>
          <DockButton icon="send" label="Ask" onClick={() => setPanel("ask")} />
          <button className="btn h-16 w-full gap-2.5 px-3 text-[16px] sm:text-[18px]" onClick={onOpenBasil}>
            <AppMark size={26} /> {NAME}
          </button>
        </nav>
      </div>

      {panel === "today" && (
        <TodayPanel basil={basil} feed={feed} weather={weather} trends={trends} now={now} mindQuestion={mindQuestion}
          onClose={close} onOpenBasil={onOpenBasil} />
      )}
      {panel === "music" && <MusicPanel basil={basil} onClose={close} />}
      {panel === "ask" && <AskPanel basil={basil} onClose={close} />}
      {panel === "scan" && <Sheet title="Scan" onClose={close} idleMs={PANEL_IDLE_MS * 2}><ScanPanel /></Sheet>}
      {!panel && <SpokenLayer basil={basil} state={state} />}
    </>
  );
}

function DockButton({ icon, label, onClick }: { icon: string; label: string; onClick: () => void }) {
  return (
    <button className="btn h-16 w-full gap-2.5 px-3 text-[16px] sm:text-[18px]" onClick={onClick}>
      <Icon name={icon} size={22} className="text-dim" /> {label}
    </button>
  );
}

/** A step cut to a few lines; a tap shows the rest (and never closes the wall behind it). */
export function FullStep({ text, className }: { text: string; className: string }) {
  const [all, setAll] = useState(false);
  return (
    <button type="button" aria-expanded={all} onClick={(e) => { e.stopPropagation(); setAll(!all); }}
      className={`mt-1.5 w-full cursor-pointer text-left leading-relaxed text-dim ${className} ${all ? "!line-clamp-none" : ""}`}>
      {text}
    </button>
  );
}

function UpNextCard({ next, unread, onOpen }: { next: UpNext | null; unread: boolean; onOpen: () => void }) {
  const empty = unread ? CALENDAR_UNREAD : "Nothing else on the calendar";
  const hot = !!next && (next.live || next.chip.endsWith("min"));
  const said = next ? `${next.live ? "On now" : "Up next"}: ${eventTitle(next.title)}, ${next.chip}` : empty;
  return (
    <button className={`deck-card press w-full p-5 text-left ${hot ? "deck-card-glow" : ""}`} onClick={onOpen} aria-label={said}>
      <div className="flex items-center gap-3">
        <span className="icon-tile hue-sky"><Icon name="calendar" size={18} /></span>
        <span className="section-title">{next?.live ? "On now" : "Up next"}</span>
        {next && <span className={`chip ml-auto px-3 py-1 text-[14px] ${hot ? "chip-glow" : ""}`}>{next.chip}</span>}
      </div>
      {next ? (
        <>
          <div className="num mt-3 text-[48px] leading-none">{next.when}</div>
          <div className="deck-display mt-2 line-clamp-2 text-[24px] leading-snug">{eventTitle(next.title)}</div>
        </>
      ) : <div className="deck-display mt-5 text-[28px] leading-snug">{empty}</div>}
    </button>
  );
}

function BriefCard({ brief, onOpen }: { brief: NonNullable<Brief>; onOpen: () => void }) {
  return (
    <button className="deck-card press w-full p-6 text-left" onClick={onOpen} aria-label="Your briefing">
      <div className="flex items-center gap-3">
        <span className="icon-tile hue-violet"><Icon name="sun" size={18} /></span>
        <span className="section-title">Your briefing</span>
        <span className="ml-auto text-[13px] text-faint">on screen {brief.minutesLeft} more min</span>
      </div>
      <p className="mt-3 line-clamp-5 whitespace-pre-line text-[19px] leading-relaxed text-text">{brief.text}</p>
    </button>
  );
}

/** A full-screen panel over the wall: its title, a big Done, and it closes by itself when nobody touches it. */
function Sheet({ title, onClose, idleMs = PANEL_IDLE_MS, children }: { title: string; onClose: () => void; idleMs?: number; children: ReactNode }) {
  useEffect(() => {
    let timer = window.setTimeout(onClose, idleMs);
    const poke = () => { window.clearTimeout(timer); timer = window.setTimeout(onClose, idleMs); };
    const kinds = ["pointerdown", "keydown", "input"];
    kinds.forEach((k) => window.addEventListener(k, poke, true));
    return () => { window.clearTimeout(timer); kinds.forEach((k) => window.removeEventListener(k, poke, true)); };
  }, [onClose, idleMs]);
  return (
    <div className="fixed inset-0 z-[60] flex flex-col bg-ink animate-rise motion-reduce:animate-none" style={{ viewTransitionName: "overlay" }} role="dialog" aria-modal="true" aria-label={title}>
      <header className="flex items-center gap-4 px-[clamp(18px,3vw,44px)] pb-3 pt-[clamp(14px,2.4vw,30px)]">
        <h2 className="page-title text-[30px]">{title}</h2>
        <button className="btn ml-auto h-14 px-8 text-[18px]" onClick={() => transit(onClose)}>Done</button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-[clamp(18px,3vw,44px)] pb-10">{children}</div>
    </div>
  );
}

function TodayPanel({ basil, feed, weather, trends, now, mindQuestion, onClose, onOpenBasil }: {
  basil: Basil; feed: Feed | null; weather: Weather | null; trends: Trends | null | undefined; now: Date;
  mindQuestion: boolean; onClose: () => void; onOpenBasil: () => void;
}) {
  const f = feed;
  // an item that opens a page goes to that page inside Basil, not a reload back onto the wall
  const open = (target: string) => {
    const tab = new URLSearchParams(target.replace(/^\?/, "")).get("tab");
    onClose();
    onOpenBasil();
    if (tab) window.setTimeout(() => window.dispatchEvent(new CustomEvent("basil:tab", { detail: tab })), 0);
  };
  return (
    <Sheet title="Today" onClose={onClose}>
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-6">
          <section className="deck-card p-6"><Agenda events={f?.calendar.events ?? []} now={now} unread={!!f?.calendar_error} /></section>
          <div className="hidden justify-center lg:flex">
            <DayRing events={f?.calendar.events ?? []} sunrise={weather?.days?.[0]?.sunrise} sunset={weather?.days?.[0]?.sunset}
              demo={f?.calendar.provider === "fixture"} unread={!!f?.calendar_error} size={240} wall />
          </div>
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          <AttentionQueue version={basil.version} exclude={["package"]} onOpen={open} />
          {f?.fresh?.next && (
            <section className="deck-card p-6">
              <div className="deck-eyebrow text-glow">Next step</div>
              <div className="deck-display mt-2 text-[24px] leading-snug">{f.fresh.next.title}</div>
              <FullStep text={f.fresh.next.first_action} className="line-clamp-3 text-[16px]" />
            </section>
          )}
          {weather && <WeatherPanel w={weather} className="" />}
          <VitalsStrip trends={trends} big />
          <div className="flex flex-wrap gap-2.5 empty:hidden">
            <ArrivingChips items={f?.arriving} />
            {(f?.heads_up ?? []).filter((x) => !x.urgent).map((x) => (
              <span key={x.key} className={`chip px-4 py-2 text-[14px] ${x.tone === "warn" ? "chip-warm" : ""}`}>
                <Icon name={x.icon} size={15} /> {x.text}
              </span>
            ))}
            <HouseChip basil={basil} />
            {mindQuestion && <span className="chip px-4 py-2 text-[14px] text-dim"><Icon name="memory" size={15} /> {NAME} has a question</span>}
          </div>
        </div>
      </div>
    </Sheet>
  );
}

const PLAY_IDEAS = ["Play something calm", "Play something upbeat", "Play my liked songs"];

function MusicPanel({ basil, onClose }: { basil: Basil; onClose: () => void }) {
  const [q, setQ] = useState("");
  const last = [...basil.messages].reverse().find((m) => m.role === "basil" && m.text);
  return (
    <Sheet title="Music" onClose={onClose}>
      <div className="mx-auto flex max-w-3xl flex-col gap-6">
        <form className="flex gap-3" onSubmit={(e) => { e.preventDefault(); const t = q.trim(); if (t) { basil.send(`Play ${t}`); setQ(""); } }}>
          <input className="input h-14 text-[18px]" value={q} onChange={(e) => setQ(e.target.value)} enterKeyHint="go"
            placeholder="A song, an artist or a playlist" aria-label="What to play" />
          <button className="btn-primary h-14 shrink-0 px-7 text-[17px]" type="submit" disabled={!q.trim()}>Play</button>
        </form>
        <div className="flex flex-wrap gap-2.5">
          {PLAY_IDEAS.map((s) => <button key={s} className="btn h-12 px-5 text-[16px]" onClick={() => basil.send(s)}>{s}</button>)}
        </div>
        <Suspense fallback={null}><NowPlaying version={basil.version} /></Suspense>
        {last && <p className="line-clamp-3 text-[17px] leading-relaxed text-dim">“{last.text}”</p>}
      </div>
    </Sheet>
  );
}

function AskPanel({ basil, onClose }: { basil: Basil; onClose: () => void }) {
  const [text, setText] = useState("");
  const recent = basil.messages.filter((m) => m.text).slice(-10).reverse(); // newest first, right under the box
  return (
    <Sheet title={`Ask ${NAME}`} onClose={onClose} idleMs={PANEL_IDLE_MS * 2}>
      {/* the box sits at the top: a full-screen app's keyboard covers the bottom of the screen */}
      <form className="mx-auto flex max-w-4xl gap-3" onSubmit={(e) => { e.preventDefault(); const t = text.trim(); if (t) { basil.send(t); setText(""); } }}>
        <input className="input h-14 text-[18px]" autoFocus value={text} onChange={(e) => setText(e.target.value)} enterKeyHint="send"
          placeholder={`Type to ${NAME}`} aria-label={`Message to ${NAME}`} />
        <button className="btn-primary h-14 shrink-0 px-7 text-[17px]" type="submit" disabled={!text.trim()}>Send</button>
      </form>
      <ul className="mx-auto mt-6 flex max-w-4xl flex-col gap-3">
        {recent.map((m, i) => (
          <li key={`${m.ts}-${i}`} className={m.role === "you"
            ? "max-w-[80%] self-end rounded-2xl bg-raised px-5 py-3 text-[17px] text-text"
            : "deck-card max-w-[92%] px-6 py-4 text-[18px] leading-relaxed"}>
            {m.role === "you" ? m.text : <Markdown text={m.text} />}
          </li>
        ))}
        {!recent.length && <li className="text-[17px] text-dim">Type anything you'd say out loud.</li>}
      </ul>
    </Sheet>
  );
}

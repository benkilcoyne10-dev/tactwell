import { NAME } from "../brand";
import { hm, md, wdl } from "../clock";
import { Suspense, lazy, useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { api, post } from "../api";
import { STATION, type Basil } from "../useBasil";
import CouldntLoad from "./CouldntLoad";
import Icon from "./Icon";
import Orb from "./Orb";
import TactwellMark from "./TactwellMark";
import HudRings from "./HudRings";
import VitalRings, { VitalLegend, type Vital } from "./VitalRings";
import TravelCard, { useTrip } from "./TravelCard";
// weekends only: loaded after first paint
const WeekendCard = lazy(() => import("./WeekendCard"));
import { MoodLine } from "./MoodLine";
import MissedDigest from "./MissedDigest";
import MorningCard from "./MorningCard";
import OvernightCard from "./OvernightCard";
// below the first screen: loaded and mounted only when scrolled near (NearView)
const KeyDatesHorizon = lazy(() => import("./KeyDatesHorizon"));
import DayRing from "./DayRing";
import { CALENDAR_UNREAD, unlockedDoors } from "../truth";
import AttentionQueue, { openHud } from "./AttentionQueue";
import CountUp from "./CountUp";
import { eventIcon, eventTitle, flightChips, gapNote, glanceOf, heroFacts, hueFor, isDeadline, packageMarkers, foldPast,
  placeName, eventDays, listedDay, weekDays, type KeyDate, type PkgMarker } from "../lib";
import { currentWeather, dayChip } from "../reviewToday";
// shown only around the move: loaded after first paint
const MoveInCard = lazy(() => import("./MoveInCard"));
// the pack card is a named export: FirstRun's default is the app-wide welcome, which App already shows
const FirstRunCard = lazy(() => import("./FirstRun").then((m) => ({ default: m.FirstRunCard })));
import ArrivingCard, { type Pkg } from "./ArrivingCard";
// below the fold: Needs you, the habits dock and the inbox sheet load in their own chunk (TodayMore.tsx)
const ExtraCards = lazy(() => import("./TodayMore").then((m) => ({ default: m.ExtraCards })));
const NeedsYou = lazy(() => import("./TodayMore").then((m) => ({ default: m.NeedsYou })));
const Dock = lazy(() => import("./TodayMore").then((m) => ({ default: m.Dock })));
const EventSheet = lazy(() => import("./TodayMore").then((m) => ({ default: m.EventSheet })));
const InboxSheet = lazy(() => import("./TodayMore").then((m) => ({ default: m.InboxSheet })));
import { Card, TileHead } from "./Tile";
import { toast } from "./Toasts";
import Sparkline, { useTrends, type Trends } from "./Sparkline";
import RadialMenu, { FocusChip, type FocusState } from "./RadialMenu";
import FocusTunnel from "./FocusTunnel";
import { MissionHud, MissionLauncher, MissionRemote } from "./MissionModes";
import NearView from "./NearView";
import { useFlags } from "./FlagSwitch";
// shown only while a step-by-step chain is running: loaded after first paint
const ChainCard = lazy(() => import("./ChainCard"));
import { useData } from "./useData";
import { EMPTY } from "../empty";
import Fresh from "./Fresh";
import TimeFits from "./TimeFits";
import { PinnedStrip } from "./Pins";
import Ring from "./Ring";
// shown only around a session or a meeting: loaded after first paint
const SessionPrepCard = lazy(() => import("./SessionPrepCard"));
// mornings only: loaded after first paint
const FeatureChip = lazy(() => import("./FeatureChip"));
import CardBoundary from "./CardBoundary";
import { SERIES } from "../tokens";
import { restLine } from "../spoken";
import { upNext } from "../station";
const HandledCard = lazy(() => import("./HandledCard"));
// the phone's own first screen (PhoneHome.tsx), in place of the clock
const PhoneHome = lazy(() => import("./PhoneHome"));
// shown only when there's a focus window or a place to leave for: loaded after first paint
const FocusWindowChip = lazy(() => import("./FocusWindowChip"));
const MissionOneThing = lazy(() => import("./MissionOneThing"));
const SinceSlept = lazy(() => import("./SinceSlept"));
const LeaveByChip = lazy(() => import("./LeaveByChip"));
// Cayenne's daily dare: a small card most of the day doesn't show
const SpiceChip = lazy(() => import("./SpiceChip"));
const NowPlaying = lazy(() => import("./NowPlaying"));

/* HUD 2.0 Today (DESIGN.md "HUD 2.0", hud/research/today/patterns.md): the assistant's face and greeting, a week
   strip, then tiles. Countdowns and counts are numbers in tiles, the day is a timeline with an icon per event, the
   one thing is a single hero card. Sentences only where a sentence is the point. */

export type Ev = { id: string; title: string; start: string; end: string; location?: string; all_day?: boolean;
  description?: string; attendees?: string[] };
type Move = { key: string; title: string; first_action: string; why: string; minutes: number; due: string;
  days_left: number | null; link: string };
export type TodayFeed = {
  now: string; user_name: string; day_kind?: { key: string; text: string } | null;
  heads_up?: { key: string; kind: string; icon: string; text: string; tone?: string; urgent?: boolean; lighter?: string; why?: string; title?: string; url?: string; draft?: string }[];
  missed?: { count: number; ids: number[]; latest: string };
  arriving?: Pkg[];
  fresh: { next: Move | null; progress: { done: number; total: number; open: number }; days_in: number | null } | null;
  calendar: { provider: string | null; events: Ev[]; week?: Ev[] }; calendar_error?: string;
  inbox: { count: number; proposals: number; top: { msg_id: string; from: string; who?: string; summary: string; kind: string }[] };
  tasks_waiting: { id: number; title: string; question: string; default_answer: string }[];
  reminders: { id: number; text: string; due: string }[];
  loops_overdue: { id: number; what: string; who: string }[];
  presence: { state: string };
  read?: DayReadT;
  suggest?: Suggestion[];
  overwhelm?: Overwhelm;
};
type OneThing = { kind: string; key: string; icon: string; title: string; first_action: string; minutes: number;
  why: string; tab: string; msg_id?: string; action?: { post: string; body: Record<string, unknown> } };
type Overwhelm = { active: boolean; mode: "auto" | "on" | "off"; reason: string; needs: number; one: OneThing | null; rest: number };
type Suggestion = { key: string; icon: string; text: string; detail: string; tab: string;
  action?: { post: string; body: Record<string, unknown> } };
type DayReadT = { phase: "morning" | "midday" | "evening"; text: string; more: number;
  facts: { kind: string; tab: string; text: string; urgent?: boolean }[] };

export const cleanSender = (s: string) => s.replace(/\s*<[^>]+>\s*$/, "").replace(/^"|"$/g, "").trim() || s;

/** The time, re-rendering once per `ms` and lined up with the clock: a minute clock ticks exactly on
 * the minute instead of re-drawing the card every second to catch it. */
function useNow(ms = 60000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    let id: number;
    const tick = () => {
      setNow(new Date());
      id = window.setTimeout(tick, ms - (Date.now() % ms) + 50);
    };
    id = window.setTimeout(tick, ms - (Date.now() % ms) + 50);
    return () => window.clearTimeout(id);
  }, [ms]);
  return now;
}

const fmtTime = (d: Date) => hm(d);

function dayLabel(d: Date, today: Date) {
  const a = new Date(d); a.setHours(0, 0, 0, 0);
  const b = new Date(today); b.setHours(0, 0, 0, 0);
  const diff = Math.round((a.getTime() - b.getTime()) / 86400000);
  return diff === 0 ? "Today" : diff === 1 ? "Tomorrow" : wdl(d);
}

export type WeatherFeed = {
  available: boolean; stale?: boolean;
  now?: { temp_f: number; feels_f: number; wind_mph: number; label: string; icon: string };
  hours?: { time: string; temp_f: number; precip_pct: number | null; icon: string; label: string }[];
  days?: { date: string; high_f: number; low_f: number; precip_pct: number | null; sunrise: string; sunset: string; label: string; icon: string }[];
};

/** The weather as one pill beside the date (tap for the hours). */
export function WeatherPill({ w, open, onToggle }: { w: WeatherFeed; open: boolean; onToggle: () => void }) {
  if (!w.available || !w.now) return null;
  const today = w.days?.[0];
  return (
    <button className={`chip tap ml-auto shrink-0 py-1 pl-2 pr-3 text-[13px] text-text hover:brightness-125 ${w.stale ? "opacity-60" : ""}`} onClick={onToggle} aria-expanded={open}
      title={`${w.stale ? "Out of date · " : ""}${w.now.label} · feels ${Math.round(w.now.feels_f)}°${open ? " · tap to hide the hours" : " · tap for the hours"}`}>
      <Icon name={w.now.icon} size={16} className="text-warm" />
      <span className="num text-[15px]">{Math.round(w.now.temp_f)}°</span>
      {today && <span className="hidden text-faint min-[360px]:inline">{Math.round(today.high_f)}° · {Math.round(today.low_f)}°</span>}
      {w.stale && <span className="text-faint">out of date</span>}
    </button>
  );
}

export function HourStrip({ w }: { w: WeatherFeed }) {
  if (!w.available || !w.hours?.length) return null;
  return (
    <div className="scroller mt-3">
      {w.hours.slice(0, 12).map((h, i) => (
        <div key={h.time} className={`flex w-[58px] flex-col items-center gap-1.5 rounded-2xl py-2.5 ${i === 0 ? "bg-white/[0.07]" : "bg-white/[0.03]"}`}>
          <span className="text-[11px] font-medium text-faint">{i === 0 && !w.stale ? "Now" : new Date(h.time).toLocaleTimeString([], { hour: "numeric" })}</span>
          <Icon name={h.icon} size={17} className="text-dim" />
          <span className="num text-[14px]">{Math.round(h.temp_f)}°</span>
          {(h.precip_pct ?? 0) >= 20 && <span className="text-[10.5px] text-sky">{h.precip_pct}%</span>}
        </div>
      ))}
    </div>
  );
}

type SnoozeOption = { until: string; label: string; at?: string };
const BASIC_SNOOZE: SnoozeOption[] = [{ until: "1h", label: "1 h" }, { until: "tonight", label: "tonight" },
  { until: "tomorrow", label: "tomorrow 7 AM" }];
const DraftReply = lazy(() => import("./DraftReply"));
type GlanceItem = { key?: string; icon: string; text: string; urgent?: boolean; detail?: string; why?: string; url?: string; draft?: string };

/** One heads-up as a tile (Athlytic's metric tile): its number up front when it has one ("3 days"), else its title. */
function GlanceCard({ c, active, onTap }: { c: GlanceItem; active: boolean; onTap: () => void }) {
  const g = glanceOf(c.text);
  const body = (
    <>
      <span className="flex items-center">
        <span className={`icon-tile icon-tile-sm hue-${hueFor(c.icon, c.urgent)}`}><Icon name={c.icon} size={14} /></span>
        {c.urgent && <span className="dot ml-auto animate-pulse bg-warn" />}
      </span>
      {g.value ? (
        <>
          <span className="mt-auto flex items-baseline gap-1.5 pt-2">
            <span className="num text-[30px] leading-none"><CountUp value={g.value} /></span>
            <span className="text-[13px] font-medium text-dim">{g.unit}</span>
          </span>
          <span className="line-clamp-2 text-[13px] leading-snug">{g.label}{g.sub && <span className="text-faint"> · {g.sub}</span>}</span>
        </>
      ) : (
        <>
          <span className="mt-auto line-clamp-2 pt-2 text-[14px] font-semibold leading-snug">{g.label}</span>
          {g.sub && <span className="line-clamp-2 text-[12.5px] leading-snug text-dim">{g.sub}</span>}
        </>
      )}
    </>
  );
  const cls = "deck-card flex min-h-[116px] min-w-0 flex-col gap-1 p-3.5 text-left";
  return c.key ? (
    <button className={`${cls} press ${active ? "ring-1 ring-glow/40" : ""}`} aria-expanded={active}
      title={c.detail ?? "Tap to snooze"} onClick={onTap}>{body}</button>
  ) : <div className={cls}>{body}</div>;
}

/** The few live facts worth a glance, as tiles: a flight leg, what Basil sees coming, what came in while you were
 *  away. Tap one to snooze it ("1 h · tonight · tomorrow"); it hides at once and stays out of anything spoken. */
function Glance({ feed, version, onTab }: { feed: TodayFeed | null; version: number; onTab: (tab: string) => void }) {
  const missed = feed?.missed;
  const [open, setOpen] = useState(false);
  const now = useNow(30000);
  const [picking, setPicking] = useState<string | null>(null);
  const [hidden, setHidden] = useState<string[]>([]);
  // Smart snooze: the choices that fit right now ("after you land", "when I'm home", "Monday 9 AM")
  const [options, setOptions] = useState<SnoozeOption[]>(BASIC_SNOOZE);
  useEffect(() => {
    if (!picking) return;
    let live = true;
    api<{ options: SnoozeOption[] }>("/api/headsup/snooze")
      .then((r) => { if (live && r.options?.length) setOptions(r.options); })
      .catch(() => { /* keep the basic three */ });
    return () => { live = false; };
  }, [picking]);
  const snooze = async (key: string, text: string, o: SnoozeOption) => {
    setPicking(null);
    setHidden((h) => [...h, key]);
    try {
      const r = await post<{ back: string }>("/api/headsup/snooze", { key, until: o.until, at: o.at, text });
      toast(`Snoozed. Back ${r.back}.`, { icon: "moon" });
    } catch {
      setHidden((h) => h.filter((k) => k !== key));
      toast("Couldn't snooze that one", { icon: "close" });
    }
  };
  // Travel day: live countdowns from the real calendar's flight legs (never the fixture calendar).
  const flights = feed && feed.calendar.provider !== "fixture" ? flightChips(feed.calendar.events, now) : [];
  const tiles: GlanceItem[] = [
    ...flights.map((f) => ({ icon: "send", text: f.text, urgent: f.tone === "warn" })),
    ...(feed?.heads_up ?? []).filter((h) => !(flights.length && h.kind === "flight") && !hidden.includes(h.key))
      .map((h) => ({ key: h.key, icon: h.icon, text: h.title ? `${h.text}: ${h.title}` : h.text, urgent: h.urgent, why: h.why, url: h.url, draft: h.draft,
        // a low-readiness day with a heavy session: the tap gives the lighter version of that session
        detail: h.lighter ? `Lighter version: ${h.lighter}` : undefined })),
  ];
  const picked = tiles.find((c) => c.key && c.key === picking);
  if (!tiles.length && !missed?.count && !open) return null;
  return (
    <section aria-label="Heads-up">
      {/* phones: two up; a tile left alone on the last row takes the full width */}
      <div className="grid grid-cols-2 gap-2.5 max-sm:[&>*:last-child:nth-child(odd)]:col-span-2 sm:grid-cols-3 xl:grid-cols-4">
        {!!missed?.count && (
          // JARVIS: "while you were away": tap for the digest of everything since you last looked
          <button className={`deck-card press flex min-h-[116px] flex-col gap-1 p-3.5 text-left ${open ? "ring-1 ring-glow/40" : ""}`}
            title={missed.latest} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            <span className="icon-tile icon-tile-sm hue-amber"><Icon name="bell" size={14} /></span>
            <span className="mt-auto flex items-baseline gap-1.5 pt-2">
              <span className="num text-[30px] leading-none"><CountUp value={missed.count} /></span>
              <span className="text-[13px] font-medium text-dim">{missed.count === 1 ? "update" : "updates"}</span>
            </span>
            <span className="text-[13px] leading-snug">while you were away</span>
          </button>
        )}
        {tiles.map((c) => (
          <GlanceCard key={c.key ?? c.text} c={c} active={!!c.key && picking === c.key}
            onTap={() => { if (c.detail) toast(c.detail, { icon: c.icon }); setPicking((p) => (p === c.key ? null : c.key!)); }} />
        ))}
      </div>
      {picked && (
        <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[13px] text-dim" role="group" aria-label="Snooze this heads-up">
          {picked.why && <p className="w-full">{picked.why}</p>}
          {picked.url && <Suspense><DraftReply url={picked.url} text={picked.draft} /></Suspense>}
          <Icon name="moon" size={14} /> Snooze until
          {options.map((o) => (
            <button key={o.until + (o.at ?? "")} className="chip py-1 text-[12.5px] hover:brightness-125" onClick={() => void snooze(picked.key!, picked.text, o)}>
              {o.label}
            </button>
          ))}
        </div>
      )}
      {open && <MissedDigest version={version} onTab={onTab} onClose={() => setOpen(false)} />}
    </section>
  );
}

/** The week strip (lean / Structured): today and the next six days, a dot for each calendar event and key date.
 *  Tap a day for what's on it. */
function WeekStrip({ events, version, unread }: { events: Ev[]; version: number; unread: boolean }) {
  const keys = useData<{ items: KeyDate[] }>("/api/keydates?days=90", version, 30 * 60000).data?.items;
  const now = useNow(60 * 60000);
  const days = useMemo(() => weekDays(now, events, keys ?? []), [now, events, keys]);
  const [pick, setPick] = useState<string | null>(null);
  const picked = days.find((d) => d.iso === pick);
  const onDay = picked ? events.filter((e) => weekDays(new Date(`${picked.iso}T12:00`), [e], [], 1)[0].events) : [];
  return (
    <section aria-label="This week">
      {/* on a phone the days touch, 48 px each at 360 wide; the clear border keeps the look of a gap */}
      <div className="grid grid-cols-7 gap-1 max-sm:-mx-1 max-sm:gap-0">
        {days.map((d) => {
          const on = d.iso === pick;
          const dots = Math.min(3, d.events);
          return (
            <button key={d.iso} aria-pressed={on} onClick={() => setPick(on ? null : d.iso)}
              title={[`${d.events} on the calendar`, ...d.dates].join(" · ")}
              className={`press flex min-w-0 flex-col items-center gap-1 rounded-2xl border-transparent bg-clip-padding pb-2 pt-1.5 max-sm:border-x-2 transition-colors duration-150 ${d.today ? "bg-glow text-on-accent" : on ? "bg-white/[0.1] text-text" : "text-text hover:bg-white/[0.05]"}`}>
              <span className={`text-[11px] font-semibold ${d.today ? "" : "text-faint"}`}>{d.today ? "Today" : d.dow}</span>
              <span className="num text-[18px] leading-none">{d.day}</span>
              <span className="flex h-1.5 items-center gap-[3px]">
                {Array.from({ length: dots }, (_, i) => <span key={i} className={`h-1.5 w-1.5 rounded-full ${d.today ? "bg-on-accent/60" : "bg-sky"}`} />)}
                {d.dates.length > 0 && <span className={`h-1.5 w-1.5 rounded-full ${d.today ? "bg-on-accent" : "bg-warn"}`} />}
              </span>
            </button>
          );
        })}
      </div>
      {picked && (
        <div className="mt-2 flex flex-col gap-1.5 rounded-2xl bg-white/[0.04] px-3.5 py-3 text-[13.5px] animate-rise">
          <span className="text-[12.5px] font-semibold text-dim">
            {picked.today ? "Today" : new Date(`${picked.iso}T12:00`).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" })}
          </span>
          {picked.dates.map((t) => (
            <span key={t} className="flex items-start gap-2"><span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-warn" />{t}</span>
          ))}
          {onDay.map((e) => (
            <span key={e.id + e.start} className="flex items-start gap-2">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-sky" />
              <span>{eventTitle(e.title)}{!e.all_day && <span className="text-faint"> · {fmtTime(new Date(e.start))}</span>}</span>
            </span>
          ))}
          {!picked.dates.length && !onDay.length && <span className="text-faint">{unread ? CALENDAR_UNREAD : `Nothing ${NAME} can see on this day yet.`}</span>}
        </div>
      )}
    </section>
  );
}

type HealthLite = { demo?: boolean; latest: Record<string, number | string | null> | null;
  readiness: { score: number | null; label: string } };

const fmtSleep = (h: number) => `${Math.floor(h)}h ${String(Math.round((h % 1) * 60)).padStart(2, "0")}m`;

/** Today's body numbers for the rings, or nothing when there's no real data (never the simulator's samples). */
function vitalsFrom(h: HealthLite | null): Vital[] {
  if (!h || h.demo || !h.latest) return [];
  const sleep = Number(h.latest.sleep_hours ?? NaN);
  const battery = Number(h.latest.body_battery ?? NaN);
  const out: Vital[] = [];
  if (h.readiness.score != null)
    out.push({ key: "ready", label: "Readiness", value: h.readiness.score, max: 100, color: SERIES.readiness, text: String(h.readiness.score) });
  if (!Number.isNaN(sleep)) out.push({ key: "sleep", label: "Sleep", value: sleep, max: 8, color: SERIES.sleep, text: fmtSleep(sleep) });
  if (!Number.isNaN(battery)) out.push({ key: "battery", label: "Battery", value: battery, max: 100, color: SERIES.body_battery, text: String(battery) });
  return out;
}

/** Basil's read on the day: one short line from real data, each fact a tap to where it came from. */
export function DayRead({ read, onTab }: { read?: DayReadT; onTab: (tab: string) => void }) {
  const [all, setAll] = useState(false);
  if (!read?.facts.length) return null;
  // one short sentence, not a run-on list: the lead facts, the rest one quiet tap away
  const { shown, rest } = heroFacts(read.facts);
  const facts = all ? [...shown, ...rest] : shown;
  return (
    <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-dim" aria-label={`${NAME}'s read on your ${read.phase}: ${read.text}`}>
      {facts.map((f, i) => {
        const t = i === 0 ? f.text.charAt(0).toUpperCase() + f.text.slice(1) : f.text;
        return (
          <span key={i}>
            {/* inline, not a <button>: a button is an inline-block, so a long fact filled the line and the
                "; " or "." after it wrapped onto a line of its own on a phone */}
            <span role="button" tabIndex={0} title={`From: ${f.kind}`}
              className={`cursor-pointer py-[15px] decoration-glow underline-offset-4 hover:underline focus-visible:underline focus-visible:outline-none ${f.urgent ? "text-warn" : ""}`}
              onClick={() => onTab(f.tab)}
              onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onTab(f.tab); } }}>{t}</span>
            {i < facts.length - 1 ? "; " : "."}
          </span>
        );
      })}
      {rest.length > 0 && (
        <button className="chip ml-2 py-0 align-baseline text-[11.5px] hover:text-text" onClick={() => setAll((x) => !x)}
          title={all ? "Show the short read" : rest.map((f) => f.text).join("; ")}>
          {all ? "less" : `+${rest.length}`}
        </button>
      )}
    </p>
  );
}

export const greetFor = (hour: number) => hour < 5 ? "Still up" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";

/** Today at rest (DESIGN.md, the Hybrid look): the date, the big clock and ONE line, and a quiet "More" for the
 *  rest of the page. No rings, no accent. Big screens keep the rest behind "More"; a phone has it below the fold. */
function Rest({ feed, basil, big, more, onRewind, onMore }: {
  feed: TodayFeed | null; basil: Basil; big: boolean; more: boolean; onRewind: () => void; onMore: () => void;
}) {
  const now = useNow();
  const hour = now.getHours();
  // The house only speaks up here when it needs him: an unlocked door or the open garage (never the simulator's).
  const h = basil.state?.house;
  const alert = h && basil.state?.hardware === "live" ? [
    ...unlockedDoors(h).map((l) => `${l.name} is unlocked`),
    ...(h.garage.open === true ? ["the garage is open"] : []),
  ].join(", ").replace(/^./, (c) => c.toUpperCase()) : "";
  const next = feed && feed.calendar.provider !== "fixture" ? upNext(feed.calendar.events, now.getTime()) : null;
  const name = feed?.user_name || "friend";
  const line = restLine({
    alert: alert && `${alert}.`,
    one: feed?.overwhelm?.active ? feed.overwhelm.one?.title : "",
    next: next && { ...next, title: eventTitle(next.title) },
    fact: feed?.read?.facts.length ? heroFacts(feed.read.facts).shown[0]?.text : "",
  }) ?? { text: `${greetFor(hour)}, ${name}.`, sub: "", warn: false };
  const small = big && more; // opened on a big screen: the clock steps back and the page gets the room
  return (
    <section aria-label="Right now" className={`@container flex flex-col items-center px-1 text-center ${small ? "py-3"
      : "min-h-[calc(100dvh-4rem)] justify-center pb-24 lg:min-h-[calc(100dvh-13rem)] lg:pb-0"}`}>
      <h1 className="sr-only">Today</h1>
      <button className="text-[14px] font-medium text-faint hover:text-text sm:text-[16px]" onClick={onRewind} title="Rewind: look back at any day">
        {now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}
      </button>
      {/* sized to its column, so the time never wraps (at 800 px wide a fixed 100 px broke into "3:5 / 5") */}
      <div data-clock className={`num mt-3 whitespace-nowrap font-light leading-[0.92] tracking-[-0.06em] ${small ? "text-[length:min(96px,30cqw)]" : "text-[length:min(260px,30cqw)]"}`}>
        {fmtTime(now).replace(/\s?[AP]M$/i, "")}
        <span className="ml-2 align-top font-sans text-[length:max(12px,1.6cqw)] font-medium tracking-[0.1em] text-faint">{hour < 12 ? "AM" : "PM"}</span>
      </div>
      <p className={`line-clamp-2 max-w-3xl leading-snug ${small ? "mt-3 text-[17px]" : "mt-6 text-[length:clamp(18px,2.6cqw,28px)]"} ${line.warn ? "text-warn" : "text-text"}`}>
        {line.text}{line.sub && <span className="text-faint"> · {line.sub}</span>}
      </p>
      {basil.caption && (
        // live captions while Basil speaks, sentence by sentence (in quiet hours the spoken-to layer stays down)
        <p key={basil.caption} aria-live="polite"
          className="mt-5 max-w-2xl animate-rise rounded-2xl bg-warm/[0.07] px-4 py-3 text-[15px] leading-snug motion-reduce:animate-none">
          {basil.caption}
        </p>
      )}
      <button className={`chip press min-h-11 px-4 text-[13px] text-faint hover:text-text ${small ? "mt-4" : "mt-9"}`} onClick={onMore}
        aria-expanded={big ? more : undefined} aria-controls="today-more">
        {small ? "Less" : "More"} <Icon name="chevron" size={13} className={small ? "-rotate-90" : "rotate-90"} />
      </button>
    </section>
  );
}

/** What changed since yesterday, the assistant's mood and a running focus block: one quiet line each. */
function QuietLines({ basil, onUs }: { basil: Basil; onUs: () => void }) {
  const changed = useData<{ items: { text: string }[] }>("/api/today/changed", basil.version, 15 * 60000);
  return (
    <div>
      {!!changed.data?.items?.length && (
        // folded to a count so it isn't a wall of text; a tap grows it (DESIGN.md "Motion 3.0")
        <details className="mt-2 text-[13px] text-faint">
          <summary className="chip press cursor-pointer list-none">Since yesterday · {changed.data.items.length}</summary>
          <ul className="mt-1.5 animate-rise space-y-1 leading-snug">
            {changed.data.items.map((it, i) => <li key={i}>{it.text.charAt(0).toUpperCase() + it.text.slice(1)}</li>)}
          </ul>
        </details>
      )}
      <MoodLine basil={basil} onOpen={onUs} />
      <FocusChip basil={basil} />
    </div>
  );
}

/** The top of the rest of Today: Basil's face beside the greeting (Lovi / ChatGO), the weather, his read on the day.
 *  Wider screens put the body's rings around the leaf. */
function Hero({ feed, basil, w, onHealth, onUs, onTab }: {
  feed: TodayFeed | null; basil: Basil; w: WeatherFeed | null; onHealth: () => void;
  onUs: () => void; onTab: (tab: string) => void;
}) {
  const now = useNow();
  const wx = w && currentWeather(w, now);
  const health = useData<HealthLite>("/api/health/summary", basil.version, 15 * 60000);
  const trends = useTrends(basil.version);
  const vitals = vitalsFrom(health.data).map((v) => (v.key === "sleep" && trends ? { ...v, trend: trends.sleep } : v));
  const vitalsDay = dayChip(health.data?.latest?.date, now); // before the watch syncs these are yesterday's
  const hour = now.getHours();
  const greet = greetFor(hour);
  const orb = basil.orb;
  // while idle the leaf's halo takes a faint tint of how Basil feels (same source as the mood line below it)
  const mood = useData<{ mood?: { feeling: string; intensity: number; color: string } }>("/api/bond", basil.version, 10 * 60000).data?.mood;
  const orbProps = { state: orb, level: basil.micLevel, speech: basil.speechLevel, tools: basil.tools, mood };
  const [hourly, setHourly] = useState(false);
  return (
    <section className="relative px-1 pt-1 sm:px-2 sm:pt-3">
      <div className="flex items-center gap-6 sm:gap-9">
        <div className="hidden sm:block">
          <RadialMenu basil={basil}>
            {vitals.length
              ? <VitalRings state={orb} vitals={vitals} size={164}><TactwellMark size={58} /></VitalRings>
              : <HudRings state={orb} size={150}><TactwellMark size={72} /></HudRings>}
          </RadialMenu>
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-3.5">
            {/* phones: Basil's face beside the greeting; hold it for the quick actions */}
            <div className="shrink-0 sm:hidden">
              <RadialMenu basil={basil} arc={[270, 380]}><Orb {...orbProps} size={54} /></RadialMenu>
            </div>
            <h2 className="page-title min-w-0 sm:text-[21px] sm:font-normal sm:tracking-[-0.01em] sm:text-dim">
              {greet}, {feed?.user_name || "friend"}.{feed?.day_kind ? <span className="text-dim sm:text-text"> {feed.day_kind.text}</span> : null}
            </h2>
            {wx && <WeatherPill w={wx} open={hourly} onToggle={() => setHourly((x) => !x)} />}
          </div>
          <DayRead read={feed?.read} onTab={onTab} />
          <QuietLines basil={basil} onUs={onUs} />
          {vitals.length > 0 && (
            <div className="mt-2.5 hidden flex-wrap items-center gap-2 sm:flex">
              <VitalLegend vitals={vitals} onClick={onHealth} className="" />
              {vitalsDay && <span className="chip py-0 text-[11.5px]">{vitalsDay}</span>}
            </div>
          )}
        </div>
      </div>
      {wx && hourly && <HourStrip w={wx} />}
    </section>
  );
}

/** Right now: up to three one-tap moves Basil worked out locally (a block starting, a promise due, a reply
 * waiting, a lift to log). One with an action is done in the tap; the rest open where it lives. */
function RightNow({ items, onTab, onChange }: { items?: Suggestion[]; onTab: (tab: string) => void; onChange: () => void }) {
  const [busy, setBusy] = useState("");
  if (!items?.length) return null;
  const tap = async (s: Suggestion) => {
    if (!s.action) { if (s.tab && s.tab !== "Today") onTab(s.tab); return; }
    setBusy(s.key);
    try {
      await post(s.action.post, s.action.body);
      toast(`Done: ${s.text.toLowerCase()}`, { icon: s.icon, tone: "done" });
      onChange();
    } catch {
      toast("That didn't go through", { tone: "warn" });
    } finally { setBusy(""); }
  };
  return (
    <Card className="p-4">
      <TileHead icon="spark" hue="basil" title="Right now" />
      <div className="mt-3 flex flex-col gap-1.5">
        {items.map((s) => (
          <button key={s.key} disabled={busy === s.key} onClick={() => void tap(s)}
            className="flex min-w-0 items-center gap-3 rounded-xl px-1.5 py-2 text-left transition-colors hover:bg-white/[0.04] disabled:opacity-60">
            <span className={`icon-tile hue-${hueFor(s.icon)}`}><Icon name={s.icon} size={16} /></span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[15px] font-medium">{s.text}</span>
              {s.detail && <span className="block truncate text-[12.5px] text-dim">{s.detail}</span>}
            </span>
            {s.action ? <span className="chip chip-glow shrink-0">Log it</span>
              : s.tab !== "Today" && <Icon name="chevron" size={15} className="shrink-0 text-faint" />}
          </button>
        ))}
      </div>
    </Card>
  );
}

/** Overwhelm mode: too much waiting, or a crunch week, and Today is just this: the single next thing, why it's
 * first, one tap to do it, and everything else one tap away. */
function OneThingCard({ ow, onTab, onChange, version }: { ow: Overwhelm; onTab: (tab: string) => void;
  onChange: () => void; version: number }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [whole, setWhole] = useState(false); // a long first action shows three lines until asked
  const one = ow.one;
  if (!one) return null;
  const setMode = async (mode: "on" | "off" | "auto") => {
    setBusy(true);
    try { await post("/api/today/overwhelm", { mode }); onChange(); }
    catch { toast("That didn't go through", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  const done = async () => {
    if (!one.action) return;
    setBusy(true);
    try {
      await post(one.action.post, one.action.body);
      toast(`Done: ${one.title}`, { icon: one.icon, tone: "done" });
      onChange();
    } catch { toast("That didn't go through", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  const open = () => (one.msg_id ? setMsg(one.msg_id) : onTab(one.tab));
  const icon = one.kind === "mail" ? "send" : one.kind === "task" ? "tasks" : "walk";
  return (
    <Card className="relative overflow-hidden p-5 sm:p-7" glow>
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="icon-tile icon-tile-sm hue-basil"><Icon name="target" size={14} /></span>
        <span className="shrink-0 text-[13px] font-semibold text-glow">One thing</span>
        <span className="ml-auto min-w-0 truncate text-[12px] text-faint [overflow-wrap:normal]" title={ow.reason}>{ow.reason}</span>
      </div>
      <h2 className="mt-4 text-[26px] font-semibold leading-tight tracking-[-0.03em] sm:text-[32px]">{one.title}</h2>
      <p className="mt-1.5 text-[14px] text-dim">First because {one.why}.</p>
      {one.first_action && (
        <div className="mt-4 flex gap-3 rounded-2xl bg-white/[0.04] p-3.5">
          <span className="icon-tile icon-tile-sm hue-basil"><Icon name={icon} size={14} /></span>
          <div className="min-w-0">
            <p className={`text-[14.5px] leading-relaxed ${whole ? "" : "line-clamp-3"}`}>{one.first_action}</p>
            {one.first_action.length > 140 && (
              <button className="mt-1 text-[12.5px] font-medium text-glow" onClick={() => setWhole((x) => !x)}>{whole ? "Less" : "More"}</button>
            )}
          </div>
        </div>
      )}
      <div className="mt-5 flex flex-wrap items-center gap-2">
        {one.action
          ? <button className="btn-primary flex-1 py-3 text-[15px] sm:flex-none sm:px-8" disabled={busy} onClick={() => void done()}>Done</button>
          : <button className="btn-primary flex-1 py-3 text-[15px] sm:flex-none sm:px-8" onClick={open}>Open</button>}
        {one.action && <button className="btn py-3" onClick={open}>Open</button>}
        {one.minutes > 0 && <span className="chip">~{one.minutes} min</span>}
      </div>
      <div className="mt-5 flex items-center gap-3 border-t border-white/5 pt-3 text-[12.5px] text-faint">
        {ow.rest > 0 && <span>{ow.rest} more waiting, held off this screen</span>}
        <button className="ml-auto hover:text-text" disabled={busy} onClick={() => void setMode("off")}>Show everything</button>
        {ow.mode === "on" && <button className="hover:text-text" disabled={busy} onClick={() => void setMode("auto")}>auto</button>}
      </div>
      {msg && <Suspense fallback={null}><InboxSheet msgId={msg} onClose={() => setMsg(null)} version={version} /></Suspense>}
    </Card>
  );
}

/** The plan's next step: a ring for how far along the plan is, the step, its first physical action, Done. */
function OneMove({ feed, onChange }: { feed: TodayFeed; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const [whole, setWhole] = useState(false); // a long first action shows three lines until tapped
  const m = feed.fresh?.next;
  if (!feed.fresh) return null;
  const p = feed.fresh.progress;
  return (
    <Card className="flex flex-col p-5" glow={!!m}>
      <TileHead icon="walk" hue="basil" title="Next on your plan">
        <Ring value={p.done} max={p.total} size={22} label={`${p.done} of ${p.total} steps done`} />
        <span className="num text-[13px] text-dim"><CountUp value={p.done} />/{p.total}</span>
      </TileHead>
      {m ? (
        <>
          <h2 className="mt-3.5 text-[21px] font-semibold leading-snug tracking-[-0.025em]">{m.title}</h2>
          <p className={`mt-1.5 text-[14.5px] leading-relaxed text-dim ${whole ? "" : "line-clamp-3"}`}
            onClick={() => setWhole((x) => !x)} title={whole ? undefined : m.first_action}>
            <span className="font-medium text-glow">First: </span>{m.first_action}
          </p>
          {(m.minutes > 0 || (m.days_left !== null && m.days_left <= 7)) && (
            <div className="mt-3 flex flex-wrap gap-2">
              {m.minutes > 0 && <span className="chip">~{m.minutes} min</span>}
              {m.days_left !== null && m.days_left <= 7 && (
                <span className={`chip ${m.days_left < 0 ? "" : "chip-warn"}`}>
                  {m.days_left < 0 ? `was due ${md(`${m.due}T12:00`)}` : m.days_left === 0 ? "due today" : `due in ${m.days_left}d`}
                </span>
              )}
            </div>
          )}
          <div className="mt-auto flex gap-2 pt-5">
            <button className="btn-primary px-5 py-2.5" disabled={busy}
              onClick={async () => { setBusy(true); try { await post(`/api/fresh-start/${m.key}`, { status: "done" }); onChange(); } finally { setBusy(false); } }}>
              Done
            </button>
            {m.link && <a className="btn px-4 py-2.5" href={m.link} target="_blank" rel="noreferrer">Open link</a>}
          </div>
        </>
      ) : <p className="mt-4 text-sm text-dim">Plan finished. Enjoy the house.</p>}
      <TimeFits onStarted={onChange} />
    </Card>
  );
}

const NO_EVENTS: Ev[] = [];
const BIG_QUERY = "(min-width: 1024px)"; // where the sidebar replaces the phone's tab bar (Tailwind's lg)

/** Your day (Structured's daily timeline): an icon circle per event on a line, the time over the title, the live one
 *  marked, a note in the gaps that matter (back to back, a squeeze, a long free stretch), deliveries on their day. */
function Timeline({ feed, at, error }: { feed: TodayFeed; at: number | null; error: string }) {
  const now = useNow(30000);
  const [ev, setEv] = useState<Ev | null>(null);
  const [showEarlier, setShowEarlier] = useState(false);
  const sample = feed.calendar.provider === "fixture";
  const trip = useTrip(sample ? NO_EVENTS : feed.calendar.events);
  // expected deliveries ride along as box markers on their day (today and tomorrow, like the calendar)
  const pkgs = useMemo(() => packageMarkers(feed.arriving ?? [], now, 2), [feed.arriving, now]);
  const groups = useMemo(() => {
    const out: [string, Ev[], PkgMarker[]][] = [];
    const add = (label: string) => {
      let g = out.find(([l]) => l === label);
      if (!g) { g = [label, [], []]; out.push(g); }
      return g;
    };
    for (const e of feed.calendar.events) {
      if (trip?.ids.has(e.id + e.start)) continue; // the travel card already shows the flights
      add(dayLabel(listedDay(e, now), now))[1].push(e);
    }
    for (const p of pkgs) add(dayLabel(new Date(`${p.day}T12:00`), now))[2].push(p);
    const order = (l: string) => (l === "Today" ? 0 : l === "Tomorrow" ? 1 : 2);
    return out.sort((a, b) => order(a[0]) - order(b[0]));
  }, [feed.calendar.events, now, trip, pkgs]);
  return (
    <Card className="p-5">
      <TileHead icon="calendar" hue="sky" title="Your day">
        {feed.calendar.provider === "google" && <span className="hidden text-[11.5px] text-faint sm:inline">Google Calendar</span>}
        {sample && <span className="chip px-2 py-0.5 text-[10.5px]">demo calendar</span>}
        <Fresh at={at} error={error} />
      </TileHead>
      {feed.calendar_error && <p className="mt-3 text-xs text-bad" title={feed.calendar_error}>{CALENDAR_UNREAD}</p>}
      {groups.length === 0 && !feed.calendar_error && <p className="mt-4 text-sm text-dim">{EMPTY.calendar()}</p>}
      <div className="mt-2 flex flex-col gap-3">
        {groups.map(([label, evs, boxes]) => {
          const { earlier, rows, slot } = label === "Today" ? foldPast(evs, now, showEarlier) : { earlier: 0, rows: evs, slot: -1 };
          const nowRow = (
            <div className="flex items-center gap-3 py-0.5">
              <span className="relative z-10 flex w-7 shrink-0 justify-center"><span className="h-2.5 w-2.5 rounded-full bg-glow ring-4 ring-panel" /></span>
              <span className="text-[12px] font-semibold text-glow">Now · {fmtTime(now)}</span>
              <span className="h-px flex-1 bg-glow/30" />
            </div>
          );
          return (
          <div key={label}>
            <div className="mb-1.5 mt-2 text-[12.5px] font-semibold text-faint">{label}</div>
            {earlier > 0 && (
              <button className="chip press mb-1.5" aria-expanded={showEarlier} onClick={() => setShowEarlier((x) => !x)}>
                Earlier · {earlier}
              </button>
            )}
            {boxes.length > 0 && (
              <ul className="mb-2 flex flex-wrap gap-1.5" aria-label={`Deliveries ${label.toLowerCase()}`}>
                {boxes.map((b) => (
                  <li key={b.id} className={`chip inline-flex max-w-full items-center gap-1 py-1 text-[12px] ${b.tone === "warn" ? "text-warm" : b.tone === "glow" ? "text-glow" : "text-dim"}`}
                    title={`${b.label}: ${b.note}`}>
                    <Icon name="package" size={12} />
                    <span className="truncate">{b.label}</span>
                    <span className="shrink-0 text-faint">· {b.note}</span>
                  </li>
                ))}
              </ul>
            )}
            {/* the line runs behind the icon circles; each circle sits on a panel-colored disc so the line stops at it */}
            <ol className="relative before:absolute before:bottom-4 before:left-[13.5px] before:top-4 before:w-px before:bg-white/[0.08] empty:hidden">
              {rows.map((e, i) => {
                const s = new Date(e.start), en = new Date(e.end);
                const live = !e.all_day && s <= now && now < en;
                const past = !e.all_day && en <= now;
                const icon = eventIcon(e.title);
                const prev = rows[i - 1];
                const gap = prev && !prev.all_day && !e.all_day && eventDays(prev).first === eventDays(prev).last
                  ? gapNote(new Date(prev.end), s, isDeadline(prev.title) || isDeadline(e.title)) : null;
                return (
                  <li key={e.id + e.start} className="relative">
                    {i === slot && nowRow}
                    {gap && (
                      <div className={`flex items-center gap-2 py-1 pl-[42px] text-[12.5px] font-medium ${gap.tone === "warn" ? "text-warn" : "text-faint"}`}>
                        {gap.tone === "warn" ? "Heads up: " : ""}{gap.text}
                      </div>
                    )}
                    <button className={`flex w-full items-start gap-3 rounded-xl py-1.5 pr-1 text-left transition-colors hover:bg-white/[0.03] ${past ? "opacity-45" : ""}`}
                      onClick={() => setEv(e)}>
                      <span className="relative z-10 shrink-0 rounded-lg bg-panel">
                        <span className={`icon-tile icon-tile-sm ${live ? "hue-basil ring-2 ring-glow/50" : `hue-${hueFor(icon)}`}`}><Icon name={icon} size={14} /></span>
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-2 text-[12px] font-medium text-faint">
                          {e.all_day ? "All day" : `${fmtTime(s)} – ${fmtTime(en)}`}
                          {live && <span className="chip chip-glow py-0 text-[11px]">Now</span>}
                        </span>
                        <span className="block text-[15.5px] font-medium leading-snug">{eventTitle(e.title)}</span>
                        {placeName(e.location ?? "") && <span className="block truncate text-[12.5px] text-faint">{placeName(e.location ?? "")}</span>}
                      </span>
                    </button>
                  </li>
                );
              })}
              {slot === rows.length && <li className="relative">{nowRow}</li>}
            </ol>
          </div>
          );
        })}
      </div>
      {ev && <Suspense fallback={null}><EventSheet ev={ev} onClose={() => setEv(null)} /></Suspense>}
    </Card>
  );
}

const VITAL_TILES = [
  { key: "body_battery", label: "Body battery", unit: "", icon: "activity", hue: "amber", color: SERIES.body_battery },
  { key: "resting_hr", label: "Resting HR", unit: "bpm", icon: "health", hue: "rose", color: SERIES.resting_hr },
  { key: "stress", label: "Stress", unit: "", icon: "wave", hue: "sky", color: SERIES.stress },
] as const;

/** Garmin's numbers as three tiles (Athlytic): an icon, the number big, a 7-day line. Only while the data is fresh
 *  (a Garmin day from today or yesterday); otherwise nothing is drawn. */
function VitalTiles({ trends, onClick }: { trends?: Trends | null; onClick: () => void }) {
  const v = trends?.vitals;
  if (!v?.fresh || !v.latest) return null;
  const latest = v.latest;
  const cells = VITAL_TILES.filter((c) => latest[c.key] != null);
  if (!cells.length) return null;
  const old = dayChip(v.as_of, new Date()); // local day, not UTC: from 6 PM the UTC date is already tomorrow
  return (
    <section className="grid grid-cols-3 gap-2.5" aria-label={`Vitals from Garmin, ${old || "today"}`}>
      {old && <span className="chip col-span-3 justify-self-start py-0 text-[11.5px]">{old}</span>}
      {cells.map((c) => (
        <button key={c.key} onClick={onClick} className="deck-card press flex min-w-0 flex-col gap-1 p-3 text-left"
          title={`${c.label}, from Garmin ${old || "today"}`}>
          <span className="flex items-center justify-between gap-1">
            <span className={`icon-tile icon-tile-sm hue-${c.hue}`}><Icon name={c.icon} size={14} /></span>
            <Sparkline values={v[c.key]} color={c.color} label={c.label} w={48} h={16} />
          </span>
          <span className="mt-1.5 flex items-baseline gap-0.5">
            <span className="num text-[26px] leading-none"><CountUp value={Math.round(latest[c.key] as number)} /></span>
            {c.unit && <span className="text-[11.5px] font-medium text-faint">{c.unit}</span>}
          </span>
          <span className="truncate text-[12px] font-medium text-dim">{c.label}</span>
        </button>
      ))}
    </section>
  );
}

/** A lazy card that only needs the bus version, in its own boundary (a plain function: same tree, less shipped). */
const own = (name: string, Card: ComponentType<{ version: number }>, version: number) => (
  <CardBoundary name={name}><Suspense fallback={null}><Card version={version} /></Suspense></CardBoundary>
);

/** Today: what matters right now, at a glance. */
export default function Today({ basil, onTab }: { basil: Basil; onTab: (tab: string) => void }) {
  const { data, reload, updatedAt, error: feedError } = useData<TodayFeed>("/api/today", basil.version, 60000);
  const weather = useData<WeatherFeed>("/api/weather", 0, 15 * 60000);
  const trends = useTrends(basil.version);
  // the focus tunnel: while a block runs, Today is just the step, the ring and "park a thought"
  const focus = useData<FocusState & { parked?: number }>("/api/focus", basil.version, 30000);
  const mission = useData<{ enabled: boolean; active: boolean }>("/api/mission-modes", basil.version, 8000);
  const [showAll, setShowAll] = useState<string | null>(null); // the block's start the user chose "show everything" for
  const flags = useFlags(basil.version);
  // At rest Today is the clock and one line. A big screen (the tablet, the desktop, the monitor) keeps everything
  // else behind "More"; below 1024 px it sits under the first screen, so a phone only has to scroll.
  const [big, setBig] = useState(() => typeof matchMedia === "function" && matchMedia(BIG_QUERY).matches);
  useEffect(() => {
    const m = matchMedia(BIG_QUERY), f = () => setBig(m.matches);
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, []);
  const [more, setMore] = useState(false);
  const moreRef = useRef<HTMLDivElement | null>(null);
  const onMore = () => {
    if (big) return setMore((x) => !x);
    moreRef.current?.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };
  if (focus.data?.active && showAll !== focus.data.start) {
    return (
      <div className="flex min-w-0 flex-col gap-4 [overflow-wrap:anywhere]">
        <CardBoundary name="FocusTunnel">
          <FocusTunnel focus={focus.data} onShowAll={() => setShowAll(focus.data?.start ?? "")} onChange={() => void focus.reload()} />
        </CardBoundary>
      </div>
    );
  }
  const phoneNow = typeof matchMedia === "function" && !matchMedia(BIG_QUERY).matches && !STATION;
  if (mission.data?.enabled && mission.data.active) {
    return (
      <div className="flex min-w-0 flex-col gap-4 [overflow-wrap:anywhere]">
        <CardBoundary name="MissionHud">
          {phoneNow ? <MissionRemote basil={basil} /> : <MissionHud basil={basil} />}
        </CardBoundary>
      </div>
    );
  }
  const go = (t: string) => { if (t !== "Today") onTab(t); };
  // overwhelm mode with a single next thing: that card and a travel day only. Active with nothing to single out
  // (all caught up), the day shows as usual instead of an empty screen.
  const narrowed = !!(data?.overwhelm?.active && data.overwhelm.one);
  const phone = !big && !STATION;
  const oneThing = narrowed && data?.overwhelm && (
    <CardBoundary name="OneThing"><OneThingCard ow={data.overwhelm} onTab={onTab} onChange={() => void reload()} version={basil.version} /></CardBoundary>
  );
  const realEvents = data && data.calendar.provider !== "fixture" ? data.calendar.events : [];
  return (
    <div className="flex min-w-0 flex-col gap-4 [overflow-wrap:anywhere]">
      {!data && feedError && <CouldntLoad what="Today" retry={() => void reload()} />}
      {/* every card in its own boundary: one that crashes shows a quiet note instead of blanking Today */}
      {/* first run only: pick the packs, then check the model on this PC. Above the rest view so a new
          install sees it; it draws nothing once a pick is saved, so Today at rest stays the clock and one line */}
      {own("FirstRun", FirstRunCard, basil.version)}
      <CardBoundary name="MissionLauncher"><MissionLauncher basil={basil} phone={phone} /></CardBoundary>
      {/* what is finished for the user; nothing finished draws nothing, so Today at rest stays the clock and one line. Mail
          and calendar in words: never on the living-room tablet */}
      {!STATION && <CardBoundary name="Handled"><Suspense fallback={null}><HandledCard version={basil.version} own={!phone} /></Suspense></CardBoundary>}
      <CardBoundary name="Rest">
        {phone
          ? <Suspense fallback={<div className="min-h-[70dvh]" />}><PhoneHome feed={data} basil={basil} w={weather.data} onTab={onTab} onChange={() => void reload()}>{oneThing || undefined}</PhoneHome></Suspense>
          : <Rest feed={data} basil={basil} big={big} more={more} onRewind={() => onTab("Rewind")} onMore={onMore} />}
      </CardBoundary>
      {(more || !big) && (
      <div id="today-more" ref={moreRef} className="flex min-w-0 scroll-mt-3 flex-col gap-4">
      <CardBoundary name="Hero">
        {phone ? <QuietLines basil={basil} onUs={() => onTab("Us")} />
          : <Hero feed={data} basil={basil} w={weather.data} onHealth={() => onTab("Health")} onUs={() => onTab("Us")} onTab={go} />}
      </CardBoundary>
      <CardBoundary name="MorningCard"><MorningCard version={basil.version} /></CardBoundary>
      {/* the one thing that matters now comes right under the greeting; in overwhelm mode it's that single next thing */}
      {!narrowed && (
        <CardBoundary name="MissionOneThing"><Suspense fallback={null}>
          <MissionOneThing version={basil.version} events={realEvents.length ? data?.calendar.week ?? realEvents : []} />
        </Suspense></CardBoundary>
      )}
      {!phone && oneThing}
      {data && <CardBoundary name="WeekStrip"><WeekStrip unread={!!data.calendar_error} events={data.calendar.provider !== "fixture" ? data.calendar.week ?? realEvents : []} version={basil.version} /></CardBoundary>}
      <CardBoundary name="Glance">
        <Glance feed={data} version={basil.version} onTab={(t) => (t === "Activity" ? onTab("Activity") : go(t))} />
      </CardBoundary>
      <CardBoundary name="PinnedStrip"><PinnedStrip version={basil.version} onTab={go} /></CardBoundary>
      {/* while music plays: what, where (the main speaker), play/pause and next */}
      {own("NowPlaying", NowPlaying, basil.version)}
      {/* mornings only, and only when something moved since 10 PM */}
      {!narrowed && own("SinceSlept", SinceSlept, basil.version)}
      {flags.owner && own("SessionPrep", SessionPrepCard, basil.version)}
      {/* the small action tiles: something to try saying, the best focus window, when to leave */}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-2.5 empty:hidden sm:grid-cols-2">
        {own("FeatureChip", FeatureChip, basil.version)}
        {own("FocusWindow", FocusWindowChip, basil.version)}
        {own("LeaveBy", LeaveByChip, basil.version)}
      </div>
      {own("Spice", SpiceChip, basil.version)}
      {/* a travel day stays visible even in overwhelm mode: the legs run on their own clock */}
      {narrowed && <CardBoundary name="TravelCard"><TravelCard events={realEvents} version={basil.version} /></CardBoundary>}
      {data && !narrowed && (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
          {/* what needs a tap first, then the day itself */}
          <div className="flex min-w-0 flex-col gap-4 empty:hidden">
            <CardBoundary name="AttentionQueue">
              <AttentionQueue version={basil.version} variant="deck" exclude={["package"]}
                onOpen={(t) => { if (t === "?chat") openHud(t); }} />
            </CardBoundary>
            <CardBoundary name="RightNow"><RightNow items={data.suggest} onTab={onTab} onChange={reload} /></CardBoundary>
            <CardBoundary name="Timeline"><Timeline feed={data} at={updatedAt} error={feedError} /></CardBoundary>
          </div>
          <div className="flex min-w-0 flex-col gap-4 empty:hidden">
            <CardBoundary name="OneMove"><OneMove feed={data} onChange={reload} /></CardBoundary>
            <CardBoundary name="Vitals"><VitalTiles trends={trends} onClick={() => onTab("Health")} /></CardBoundary>
            {/* the day as a dial: wide screens, where it has the room (the timeline is the phone's version) */}
            <div className="hidden sm:block">
              <CardBoundary name="DayRing">
                <DayRing unread={!!data.calendar_error} events={data.calendar.events} sunrise={weather.data?.days?.[0]?.sunrise} sunset={weather.data?.days?.[0]?.sunset}
                  demo={data.calendar.provider === "fixture"} />
              </CardBoundary>
            </div>
            {/* when they matter: travel, packages, the move */}
            <CardBoundary name="TravelCard"><TravelCard events={realEvents} version={basil.version} /></CardBoundary>
            <CardBoundary name="Arriving"><ArrivingCard packages={data.arriving} onChange={() => void reload()} /></CardBoundary>
            <CardBoundary name="Overnight"><OvernightCard version={basil.version} onTab={onTab} /></CardBoundary>
          </div>
          {/* below the first screen on a phone: each mounts (and fetches) only when scrolled near */}
          {/* (one placeholder holds the spot; once mounted the cards sit straight in the grid, no wrapper) */}
          <NearView minHeight={160} eager={!flags.on("21-today-stays-fast")}>
            <CardBoundary name="Extra">{flags.cards && <ExtraCards cards={flags.cards} version={basil.version} />}</CardBoundary>
            <CardBoundary name="Weekend"><WeekendCard version={basil.version} onPlan={() => onTab("Fresh start")} /></CardBoundary>
            {flags.owner && <><CardBoundary name="MoveIn"><MoveInCard basil={basil} onPlan={() => onTab("Fresh start")} /></CardBoundary>
            <CardBoundary name="Chain"><ChainCard version={basil.version} /></CardBoundary></>}
            <CardBoundary name="NeedsYou"><NeedsYou feed={data} onOpen={onTab} version={basil.version} onChange={() => void reload()} /></CardBoundary>
            <CardBoundary name="KeyDates"><KeyDatesHorizon version={basil.version} /></CardBoundary>
            <CardBoundary name="Dock"><Dock basil={basil} onTab={onTab} /></CardBoundary>
          </NearView>
        </div>
      )}
      </div>
      )}
    </div>
  );
}

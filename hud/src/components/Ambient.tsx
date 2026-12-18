import { NAME } from "../brand";
import { Suspense, lazy, useEffect, useState } from "react";
import { STATION, type Basil } from "../useBasil";
import { nightUrgent, nightView, stationLabel, wallBriefing } from "../lib";
import Icon from "./Icon";
import Orb from "./Orb";
import HudRings from "./HudRings";
import OfflineBanner from "./OfflineBanner";
import { useData } from "./useData";
import { wallChips } from "../wall";
import { WIDE_QUERY } from "../wide";
import { photoUrl } from "./homePhotos";
import ActivityTicker from "./ActivityTicker";
import AttentionQueue from "./AttentionQueue";
import DayRing from "./DayRing";
import { useTrends, VitalsStrip } from "./Sparkline";
import { greeting } from "../presence";
import { useFlags } from "./FlagSwitch";
import { usePresence } from "./usePresence";
import StationHome, { Agenda, ArrivingChips, Clock, FullStep, HouseChip, WallFocus, WeatherPanel, type Feed, type Weather } from "./StationHome";

const NowPlaying = lazy(() => import("./NowPlaying"));

function useNow(ms = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const id = window.setInterval(() => setNow(new Date()), ms); return () => window.clearInterval(id); }, [ms]);
  return now;
}

/** Burn-in protection for wall tablets: drift the whole layout a few pixels every minute. */
function usePixelShift() {
  const [shift, setShift] = useState({ x: 0, y: 0 });
  useEffect(() => {
    const id = window.setInterval(() => setShift({ x: Math.round(Math.random() * 12 - 6), y: Math.round(Math.random() * 10 - 5) }), 60000);
    return () => window.clearInterval(id);
  }, []);
  return shift;
}

/** Full-screen wall display: clock, weather, agenda, the next step and live captions over a slowly
 * drifting photo of the house. Dims to an amber bedside clock in quiet hours. Tap or Esc to exit.
 * On a station (the wall tablet) the day view is StationHome: calm, with a dock of big touch targets. */
export default function Ambient({ basil, onClose }: { basil: Basil; onClose: () => void }) {
  const now = useNow();
  const shift = usePixelShift();
  const feed = useData<Feed>("/api/today", basil.version, 60000);
  const weather = useData<Weather>("/api/weather", 0, 15 * 60000);
  const mind = useData<{ question: { question: string } | null }>("/api/mind", 0, 30 * 60000);
  const layout = useData<{ layout: { photos?: Record<string, { file: string }> } | null }>("/api/home/layout", 0);
  const photo = layout.data?.layout?.photos?.front_exterior?.file;
  const [wokeAt, setWokeAt] = useState(0);
  const trends = useTrends(basil.version);

  const quiet = !!basil.state?.quiet_hours?.now;
  // the bedside clock: quiet hours, or after 10 PM (until 6) whatever the quiet-hours setting says. A tap or
  // motion brings the full display back for two minutes, then it dims again by itself.
  const night = nightView({ hour: now.getHours(), quiet, speaking: basil.speaking, wokeAtMs: wokeAt, nowMs: now.getTime() });
  // motion wakes it: in this station's own room when one matches its name, otherwise anywhere in the house
  const rooms = basil.state?.house?.rooms ?? {};
  const watched = Object.keys(rooms).filter((k) => STATION && k.includes(STATION));
  const moving = (watched.length ? watched : Object.keys(rooms)).some((k) => rooms[k]?.motion);
  useEffect(() => { if (moving) setWokeAt(Date.now()); }, [moving]);
  // a station tablet's own front camera: walking up wakes it and greets; an empty room dims it; the room's light
  // sets the brightness. Frames stay in memory on the tablet (usePresence); nothing is stored or sent.
  const flags = useFlags(basil.version);
  const [greetAt, setGreetAt] = useState(0);
  // only once the switches have loaded, so a switched-off camera never starts even briefly
  const seen = usePresence(!!STATION && flags.switches.length > 0 && flags.on("23-wakes-when-you-walk-up"), () => {
    setWokeAt(Date.now());
    setGreetAt(Date.now());
  });
  const greet = greetAt && now.getTime() - greetAt < 8000 ? greeting(now.getHours()) : "";
  const glow = seen.live ? (seen.present ? seen.brightness : Math.min(seen.brightness, 0.2)) : 1;
  // the station camera sees an empty room: drifting and looping things hold still (index.css .still, and the orb)
  const still = seen.live && !seen.present && !basil.speaking;
  const state = basil.orb;
  const last = [...basil.messages].reverse().find((m) => m.role === "basil" && m.text);
  const f = feed.data;
  const waiting = (f?.inbox.proposals ?? 0) + (f?.tasks_waiting.length ?? 0);
  const h = basil.state?.house;
  // the morning briefing stays on the wall for 10 minutes after it's written, to read while getting ready
  const brief = wallBriefing(basil.events, now.getTime() / 1000);
  // across the room, four chips read at a glance; the rest are one glance away on Today
  const chips = wallChips(f?.heads_up, 4);
  // the curved monitor: Basil takes the middle of the curve, with the time on one side and the day on the other
  const wide = typeof matchMedia === "function" && matchMedia(WIDE_QUERY).matches; // the wall re-renders every second

  return (
    <div className={`fixed inset-0 z-50 cursor-pointer overflow-y-auto overflow-x-hidden lg:overflow-hidden ${still ? "still" : ""}`}
      style={{ background: "var(--color-ink)", isolation: "isolate", filter: glow < 1 ? `brightness(${glow})` : undefined, transition: "filter 1.5s" }}
      onClick={STATION ? undefined : onClose} role="dialog" aria-label={STATION ? `${stationLabel(STATION)} station` : "Ambient display"}>
      {/* this screen covers the app's own banner, so it says for itself when Basil is out of reach */}
      <div className="absolute inset-x-0 top-14 z-10 mx-auto w-fit max-w-[90vw]" onClick={(e) => e.stopPropagation()}>
        <OfflineBanner basil={basil} />
      </div>
      {/* background: the house, drifting (Ken Burns), darkened for legibility */}
      {photo && !night && (
        <div className="ambient-drift pointer-events-none fixed inset-[-6%] bg-cover bg-center opacity-[0.32]"
          style={{ backgroundImage: `url("${photoUrl(photo)}")` }} />
      )}
      {/* a neutral graphite scrim for legibility; no colored light behind the content (DESIGN.md) */}
      <div className="pointer-events-none fixed inset-0 bg-[linear-gradient(90deg,rgba(8,9,10,0.92)_0%,rgba(8,9,10,0.55)_55%,rgba(8,9,10,0.85)_100%)]" />

      {night ? (
        // red-shifted and dim so it doesn't light the room; a tap anywhere brightens it (it never exits from here)
        <div className="flex h-full flex-col items-center justify-center text-center transition-transform duration-[2000ms]"
          style={{ transform: `translate(${shift.x * 3}px, ${shift.y * 3}px)`, filter: "brightness(0.75)" }}
          onClick={(e) => { e.stopPropagation(); setWokeAt(Date.now()); }}>
          <Clock now={now} night />
          {nightUrgent(h, f?.heads_up).map((u) => (
            <div key={u.key} className="mt-6 flex items-center gap-2 text-lg text-night/80">
              <span className="dot animate-pulse bg-night" /> {u.text}
            </div>
          ))}
          <span className="mt-10 text-xs text-night/30">Tap to brighten</span>
        </div>
      ) : STATION ? (
        <StationHome basil={basil} now={now} shift={shift} feed={f ?? null} weather={weather.data ?? null} brief={brief}
          greet={greet} trends={trends} mindQuestion={!!mind.data?.question} onOpenBasil={onClose} />
      ) : (
        <div className={`relative grid min-h-full gap-8 p-[clamp(20px,4vw,56px)] pb-28 lg:h-full lg:pb-[clamp(20px,4vw,56px)] transition-transform duration-[2000ms] ${wide ? "lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)_minmax(0,1fr)]" : "lg:grid-cols-[1.1fr_1fr]"}`}
          style={{ transform: `translate(${shift.x}px, ${shift.y}px)` }}>
          {/* left: time + weather */}
          <div className="flex min-w-0 flex-col justify-center">
            {greet && <div className="mb-2 text-[clamp(18px,2vw,28px)] text-glow animate-rise" aria-live="polite">{greet}</div>}
            <Clock now={now} night={false} />
            {weather.data && <WeatherPanel w={weather.data} />}
            <div className="mt-6"><VitalsStrip trends={trends} big /></div>
            {/* what's playing, readable across the room (read-only: a tap here closes the wall) */}
            <div className="mt-6 empty:hidden"><Suspense fallback={null}><NowPlaying version={basil.version} wall /></Suspense></div>
            <div className="mt-6 flex flex-wrap gap-2.5 empty:hidden"><ArrivingChips items={f?.arriving} /></div>
          </div>

          {/* right: agenda, the next step, what Basil wants to know */}
          <div className={`flex min-w-0 flex-col justify-center gap-6 ${wide ? "lg:order-3" : ""}`}>
            {brief && (
              <div className="rounded-3xl border border-white/[0.09] bg-black/40 p-6 backdrop-blur-md animate-rise motion-reduce:animate-none">
                <div className="flex items-baseline gap-3 text-[12px] font-medium text-faint">
                  <Icon name="sun" size={14} className="text-glow" /> Your briefing
                  <span className="ml-auto font-mono text-[12px] font-normal normal-case tracking-normal text-faint">on screen {brief.minutesLeft} more min</span>
                </div>
                <p className="mt-3 line-clamp-[8] whitespace-pre-line text-[19px] leading-relaxed text-text">{brief.text}</p>
              </div>
            )}
            <AttentionQueue version={basil.version} exclude={["package"]} />
            <WallFocus basil={basil} />
            <div className="grid gap-6 xl:grid-cols-[auto_minmax(0,1fr)]">
              <div className="hidden lg:block">
                <DayRing events={f?.calendar.events ?? []} sunrise={weather.data?.days?.[0]?.sunrise} sunset={weather.data?.days?.[0]?.sunset}
                  demo={f?.calendar.provider === "fixture"} unread={!!f?.calendar_error} size={260} wall />
              </div>
              <div className="rounded-3xl border border-white/[0.07] bg-black/35 p-6 backdrop-blur-md">
                <Agenda events={f?.calendar.events ?? []} now={now} unread={!!f?.calendar_error} />
              </div>
            </div>
            {f?.fresh?.next && (
              <div className="rounded-3xl border border-glow/20 bg-glow/[0.05] p-6 backdrop-blur-md">
                <div className="text-[12px] font-medium text-glow">Next step</div>
                <div className="deck-display mt-2 text-[24px] leading-snug">{f.fresh.next.title}</div>
                <FullStep text={f.fresh.next.first_action} className="line-clamp-2 text-[15px]" />
              </div>
            )}
            <div className="flex flex-wrap gap-2.5">
              {chips.shown.map((x) => (
                <span key={x.key} className={`chip px-4 py-2 text-[14px] ${x.urgent ? "chip-warn" : x.tone === "warn" ? "chip-warm" : ""}`}>
                  {x.urgent && <span className="dot animate-pulse bg-warn" />}<Icon name={x.icon} size={15} /> {x.text}
                </span>
              ))}
              {chips.more > 0 && <span className="chip px-4 py-2 text-[14px] text-dim">+{chips.more} more on Today</span>}
              {waiting > 0 && <span className="chip chip-glow px-4 py-2 text-[14px]"><Icon name="send" size={15} /> {waiting} waiting for your yes</span>}
              <HouseChip basil={basil} />
              {mind.data?.question && (
                <span className="chip px-4 py-2 text-[14px] text-dim" title={mind.data.question.question}>
                  <Icon name="memory" size={15} /> {NAME} has a question
                </span>
              )}
            </div>
          </div>

          {/* bottom: Basil + live caption */}
          <div className={`pointer-events-none flex items-center justify-center px-6 ${wide ? "flex-col gap-10 text-center lg:order-2" : "gap-4 lg:absolute lg:inset-x-0 lg:bottom-[clamp(16px,3vw,36px)]"}`}>
            <HudRings state={state} size={wide ? 520 : 72}><Orb state={state} level={basil.micLevel} speech={basil.speechLevel} tools={basil.tools} size={wide ? 300 : 40} /></HudRings>
            <div className="min-w-0">
              {basil.caption ? (
                // live captions: the sentence Basil is saying right now
                <p key={basil.caption} aria-live="polite" className="line-clamp-2 max-w-3xl animate-rise text-[24px] leading-snug text-text motion-reduce:animate-none">
                  {basil.caption}
                </p>
              ) : last && (
                <p className={`line-clamp-2 max-w-3xl transition-all duration-500 ${state === "speaking" ? "text-[22px] text-text" : "text-[15px] text-dim"}`}>
                  “{last.text}”
                </p>
              )}
              <ActivityTicker basil={basil} className="mt-1 text-[13px]" />
            </div>
          </div>
        </div>
      )}
      {!STATION && <p className="pointer-events-none absolute right-5 top-4 text-[11px] text-white/20">Tap or Esc to return</p>}
    </div>
  );
}

import { hm } from "../clock";
import { useEffect, useMemo, useState } from "react";
import { arcPath, dayRing, ringAngle, type RingArc, type RingEvent } from "../lib";
import { CALENDAR_UNREAD } from "../truth";
import { DEEPEST, ringLayout } from "../ringLayout";

const fmt = (ms: number) => hm(ms).replace(":00", "");
const dur = (min: number) => (min >= 60 ? `${Math.floor(min / 60)} h${min % 60 ? ` ${min % 60} m` : ""}` : `${min} m`);

const S = 232, C = S / 2;
const R_SUN = 106, R_EV = 92, LANE = 11, W_EV = 9;
const LIT = "rgb(126,159,217)", QUIET = "rgba(255,255,255,0.22)";
/** The point `r` out from the centre at a dial angle (0 at the top, clockwise). */
const at = (deg: number, r: number) => {
  const rad = ((deg - 90) * Math.PI) / 180;
  return [C + r * Math.cos(rad), C + r * Math.sin(rad)] as const;
};

/** A JARVIS chronometer: the whole day as a 24-hour dial. Daylight from sunrise to sunset on the rim,
 * today's events as arcs (overlaps stacked inward), free blocks of 45 min or more left in the waking day
 * lit in green, and a now-hand. Tap an arc for what it is; the centre says what's now and the next free time. */
export default function DayRing({ events, sunrise, sunset, demo = false, unread = false, size = S, wall = false }: {
  events: RingEvent[]; sunrise?: string; sunset?: string; demo?: boolean; unread?: boolean;
  /** rendered size in px (the drawing scales); `wall` uses the wall display's glass panel and bigger type */
  size?: number; wall?: boolean;
}) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const id = window.setInterval(() => setNow(new Date()), 60000); return () => window.clearInterval(id); }, []);
  const ring = useMemo(() => {
    const r = dayRing(unread ? [] : events, now);
    return unread ? { ...r, free: [] } : r; // an unread calendar lights no free time
  }, [events, unread, now]);
  const [pick, setPick] = useState<RingArc | null>(null);
  const day0 = new Date(now).setHours(0, 0, 0, 0);
  const rise = sunrise ? ringAngle(Date.parse(sunrise), day0) : null;
  const set = sunset ? ringAngle(Date.parse(sunset), day0) : null;

  const live = ring.arcs.find((a) => a.live);
  const freeNow = ring.free.find((f) => f.start <= now.getTime() + 60000);
  const nextFree = ring.free.find((f) => f !== freeNow);
  const fit = ringLayout(Math.max(0, ...ring.arcs.map((a) => a.lane)));
  const [x1, y1] = at(ring.nowAngle, fit.labelR + 10), [x2, y2] = at(ring.nowAngle, R_SUN + 6);
  const line = unread ? CALENDAR_UNREAD : pick ? `${pick.title} · ${fmt(pick.start)}–${fmt(pick.end)}`
    : live ? `Now: ${live.title} till ${fmt(live.end)}`
    : freeNow ? `Free till ${fmt(freeNow.end)}`
    : nextFree ? `Next free ${fmt(nextFree.start)} (${dur(nextFree.minutes)})` : "No free block left today";

  return (
    <div className={wall ? "rounded-3xl border border-white/[0.07] bg-black/35 p-5 backdrop-blur-md" : "deck-card p-5"}
      onClick={wall ? (e) => e.stopPropagation() : undefined}>
      <div className="flex items-baseline gap-2">
        <span className={wall ? "text-[13px] font-semibold uppercase tracking-[0.18em] text-faint" : "deck-eyebrow"}>Your day</span>
        {demo && <span className="chip px-2 py-0.5 text-[10.5px]">demo calendar</span>}
        <span className="ml-auto text-[12px] text-faint">
          {unread ? "" : ring.free.length ? `${dur(ring.free.reduce((n, f) => n + f.minutes, 0))} free` : `${ring.arcs.length} on today`}
        </span>
      </div>
      <div className="relative mx-auto mt-2" style={{ width: size, height: size, maxWidth: "100%" }}>
        <svg viewBox={`0 0 ${S} ${S}`} width="100%" height="100%" role="img"
          aria-label={unread ? `24-hour day ring: ${CALENDAR_UNREAD}` : `24-hour day ring: ${ring.arcs.length} events today, ${ring.free.length} free blocks left`}>
          {/* rim: night all round, daylight from sunrise to sunset */}
          <circle cx={C} cy={C} r={R_SUN} fill="none" stroke="rgba(150,170,255,0.12)" strokeWidth={3} />
          {rise !== null && set !== null && set > rise && (
            <path d={arcPath(C, R_SUN, rise, set)} fill="none" stroke="rgba(240,211,154,0.55)" strokeWidth={3} strokeLinecap="round" />
          )}
          {/* hour ticks every 3 h */}
          {Array.from({ length: 8 }, (_, i) => {
            const [a, b] = at(i * 45, R_SUN + 4), [c, d] = at(i * 45, R_SUN + (i % 2 ? 7 : 10));
            return <line key={i} x1={a} y1={b} x2={c} y2={d} stroke={QUIET} strokeWidth={1.2} />;
          })}
          {/* event track, free blocks lit, then events */}
          <circle cx={C} cy={C} r={R_EV} fill="none" stroke="rgba(255,255,255,0.05)" strokeWidth={W_EV + 2} />
          {ring.free.map((f) => (
            <path key={f.start} d={arcPath(C, R_EV, f.a0, f.a1)} fill="none" stroke="rgba(126,159,217,0.28)" strokeWidth={W_EV + 2}>
              <title>{`Free ${fmt(f.start)}–${fmt(f.end)} (${dur(f.minutes)})`}</title>
            </path>
          ))}
          {ring.arcs.map((a) => (
            <path key={a.key} d={arcPath(C, R_EV - Math.min(a.lane, DEEPEST) * LANE, a.a0, Math.max(a.a1, a.a0 + 1.5))} fill="none"
              strokeWidth={W_EV} strokeLinecap="round" className="cursor-pointer"
              stroke={a.live ? LIT :a.past ? QUIET : "rgba(150,200,255,0.85)"}
              opacity={pick && pick !== a ? 0.45 : 1}
              onClick={() => setPick(pick === a ? null : a)}>
              <title>{`${a.title} · ${fmt(a.start)}–${fmt(a.end)}`}</title>
            </path>
          ))}
          {/* now hand */}
          <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={LIT} strokeWidth={2} strokeLinecap="round" />
          <circle cx={x2} cy={y2} r={3.5} fill={LIT} />
          {/* quarter labels */}
          {["12a", "6a", "12p", "6p"].map((l, i) => {
            const [x, y] = at(i * 90, fit.labelR);
            return <text key={l} x={x} y={y + 3.5} textAnchor="middle" fontSize={9.5} fill="rgba(255,255,255,0.3)">{l}</text>;
          })}
        </svg>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center"
          style={{ padding: `0 ${(1 - fit.textShare) * 50}%` }}>
          {!wall && <div className="deck-display whitespace-nowrap text-[22px] leading-none">{hm(now)}</div>}
          <div className={`mt-1.5 line-clamp-2 ${wall ? "text-[15px]" : "text-[11.5px]"} leading-snug ${live && !pick ? "text-glow" : "text-dim"}`}>{line}</div>
        </div>
      </div>
      {sunrise && sunset && (() => {
        // the daylight line that used to be a bar under the hero
        const r = Date.parse(sunrise), s = Date.parse(sunset), t = now.getTime();
        const left = Math.round((s - t) / 60000);
        const mid = t >= r && t <= s ? `${dur(left)} of daylight left` : t < r ? `sunrise at ${fmt(r)}` : "after sunset";
        return (
          // the words wrap to their own line: three across is wider than the wall's panel
          <div className="mt-1 flex flex-wrap justify-between font-mono text-[10.5px] text-faint">
            <span>↑ {fmt(r)}</span><span>↓ {fmt(s)}</span><span className="w-full text-center text-dim">{mid}</span>
          </div>
        );
      })()}
    </div>
  );
}

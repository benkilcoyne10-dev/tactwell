import { useEffect, useId, useState, type KeyboardEvent, type MouseEvent } from "react";
import { LIGHT, T, withAlpha } from "../tokens";
import { arcPath, DEMO_PLAN, demoStart, liveShapes, playBeat, toggleDoor, toggleLight, type DemoState } from "../demoPlan";

const LAMP = LIGHT[0].css;
const BEAT_MS = 2600;
// CSS reduced-motion rules don't reach SVG <animate>, and a story that plays itself is motion too
const still = () => globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
// a tap or the keyboard; a mouse press doesn't take focus, so the keyboard's focus ring only shows for the keyboard
const press = (go: () => void) => ({ role: "button", tabIndex: 0, onClick: go, onMouseDown: (e: MouseEvent) => e.preventDefault(),
  onKeyDown: (e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } } });

/** The sample floor plan for the synthetic demo: a made-up small house drawn from demoPlan.ts, never the real one,
 *  with made-up lights, doors and motion. It plays a short evening on its own; tap a room for its light or a door to
 *  open it. It takes no props and reads no state, so no device, room name or photo can reach it. It scales with its
 *  card, capped at 560px wide so the desktop side panel doesn't blow it up. */
export default function DemoFloorPlan() {
  const [demo, setDemo] = useState<DemoState>(demoStart);
  const [beat, setBeat] = useState(0);
  const [playing, setPlaying] = useState(() => !still());
  const glow = useId().replace(/:/g, "");
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setBeat((b) => b + 1), BEAT_MS);
    return () => clearInterval(t);
  }, [playing]);
  useEffect(() => { if (beat > 0) setDemo((s) => playBeat(s, beat - 1)); }, [beat]);
  const tap = (next: (s: DemoState) => DemoState) => { setPlaying(false); setDemo(next); };
  const flip = (room: string) => tap((s) => toggleLight(s, room)), swing = (door: string) => tap((s) => toggleDoor(s, door));
  const shapes = liveShapes(demo.open);
  const pad = 6;
  const lit = DEMO_PLAN.rooms.filter((r) => demo.lights.includes(r.id)).map((r) => r.label);
  const front = demo.open.includes("front-door");
  const motionRoom = DEMO_PLAN.rooms.find((r) => r.id === demo.motion);
  return (
    <section className="deck-card p-5" aria-labelledby="demo-plan-title">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="demo-plan-title" className="section-title text-[15.5px]">Sample house</h3>
        <span className="chip">Demo</span>
        <div className="seg ml-auto" role="group" aria-label="Demo playback">
          <button aria-pressed={playing} data-active={playing} onClick={() => setPlaying((p) => !p)}>{playing ? "Pause" : "Play"}</button>
          <button onClick={() => { setDemo(demoStart()); setBeat(0); }}>Reset</button>
        </div>
      </div>
      <p className="mt-0.5 text-[12.5px] text-dim">A made-up house to try things on. Tap a room for its light, or a door to open it.</p>
      <p className="mt-2 font-mono text-[11.5px] text-faint" aria-live="polite">
        <span className="text-warm">{demo.at}</span> · {demo.say}
      </p>
      <svg viewBox={`${-pad} ${-pad} ${DEMO_PLAN.width + pad * 2} ${DEMO_PLAN.height + pad * 2}`} className="mt-3 h-auto w-full max-w-[560px] select-none"
        role="group" aria-label="Sample house floor plan: every room opens off the hall">
        <defs>
          <radialGradient id={glow}>
            <stop offset="0" stopColor={LAMP} stopOpacity={0.5} />
            <stop offset="1" stopColor={LAMP} stopOpacity={0.14} />
          </radialGradient>
        </defs>
        {DEMO_PLAN.rooms.map((r) => {
          const on = demo.lights.includes(r.id);
          return (
            <g key={r.id} {...press(() => flip(r.id))} aria-pressed={on} aria-label={`${r.label} light`} className="cursor-pointer">
              <rect x={r.x} y={r.y} width={r.w} height={r.h} fill={withAlpha(T.glow, 0.05)} />
              <rect x={r.x} y={r.y} width={r.w} height={r.h} fill={`url(#${glow})`} opacity={on ? 1 : 0} style={{ transition: "opacity .4s" }} />
            </g>
          );
        })}
        {shapes.map((sh, i) => {
          if (sh.kind === "wall") return <line key={i} x1={sh.seg.a.x} y1={sh.seg.a.y} x2={sh.seg.b.x} y2={sh.seg.b.y} stroke={T.glow} strokeWidth={4} strokeLinecap="square" pointerEvents="none" />;
          if (sh.kind === "window") {
            const h = sh.seg.a.y === sh.seg.b.y, o = 2.5;
            return (
              <g key={i} stroke={T.sky} strokeWidth={1.25} strokeOpacity={0.8} pointerEvents="none">
                <line x1={sh.seg.a.x - (h ? 0 : o)} y1={sh.seg.a.y - (h ? o : 0)} x2={sh.seg.b.x - (h ? 0 : o)} y2={sh.seg.b.y - (h ? o : 0)} />
                <line x1={sh.seg.a.x + (h ? 0 : o)} y1={sh.seg.a.y + (h ? o : 0)} x2={sh.seg.b.x + (h ? 0 : o)} y2={sh.seg.b.y + (h ? o : 0)} />
              </g>
            );
          }
          if (sh.kind === "door-leaf") {
            const open = !!sh.door && demo.open.includes(sh.door);
            return <line key={i} x1={sh.seg.a.x} y1={sh.seg.a.y} x2={sh.seg.b.x} y2={sh.seg.b.y} stroke={!open ? T.dim : sh.door === "front-door" ? T.warn : T.glow} strokeWidth={open ? 2 : 3} strokeLinecap="round" pointerEvents="none" />;
          }
          if (sh.kind === "door-arc") return <path key={i} d={arcPath(sh)} fill="none" stroke={T.glow} strokeWidth={1.25} strokeOpacity={0.6} strokeDasharray="3 3" pointerEvents="none" />;
          const on = lit.includes(sh.text);
          return (
            <g key={i} pointerEvents="none">
              <text x={sh.at.x} y={sh.at.y} textAnchor="middle" dominantBaseline="middle" fill={on ? T.ink : T.text} fontSize={sh.small ? 14 : 16} fontWeight={600}>{sh.text}</text>
              <circle cx={sh.at.x} cy={sh.at.y + (sh.small ? 15 : 18)} r={3.5} fill={on ? LAMP : "none"} stroke={on ? T.ink : T.faint} strokeWidth={1.25} />
            </g>
          );
        })}
        {/* a wide invisible target over each doorway, since the leaf itself is too thin to tap */}
        {DEMO_PLAN.openings.filter((o) => o.kind === "door").map((o) => {
          const x = Math.min(o.gap.a.x, o.gap.b.x), y = Math.min(o.gap.a.y, o.gap.b.y), h = o.gap.a.y === o.gap.b.y;
          return (
            <rect key={o.id} {...press(() => swing(o.id))} aria-pressed={demo.open.includes(o.id)} aria-label={o.id.replace("2", " 2").replace("-", " ").replace(/^\w/, (c) => c.toUpperCase())}
              x={h ? x : x - 10} y={h ? y - 10 : y} width={h ? 30 : 20} height={h ? 20 : 30} fill="transparent" className="cursor-pointer" />
          );
        })}
        {motionRoom && (
          <g key={motionRoom.id} pointerEvents="none" transform={`translate(${motionRoom.x + motionRoom.w - 14} ${motionRoom.y + 14})`}>
            <circle r={8} fill="none" stroke={T.warn} strokeWidth={1.5}>
              {!still() && <animate attributeName="r" values="4;11;4" dur="1.6s" repeatCount="indefinite" />}
              {!still() && <animate attributeName="stroke-opacity" values="1;0;1" dur="1.6s" repeatCount="indefinite" />}
            </circle>
            <circle r={3.5} fill={T.warn} />
          </g>
        )}
      </svg>
      <div className="mt-3 flex flex-wrap gap-2 text-[12px]">
        <span className="chip"><span aria-hidden className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: lit[0] ? LAMP : T.faint }} />{lit.length} lights on</span>
        <span className={front ? "chip chip-warn" : "chip"}>Front door {front ? "open" : "closed"}</span>
        <span className="chip"><span aria-hidden className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: motionRoom ? T.warn : T.faint }} />{motionRoom ? `Motion in ${motionRoom.label}` : "No motion"}</span>
      </div>
    </section>
  );
}

import { ringsShown } from "../spoken";

import { T } from "../tokens";

const RING_COLOR: Record<string, string> = {
  idle: "126,159,217", thinking: "150,200,255", speaking: "240,211,154", offline: "110,120,115", listening: "242,134,122",
};

/** JARVIS-style instrument rings around Basil's leaf: ticks, a counter-rotating dashed ring, and a fast arc
 * while thinking. Hidden at rest (DESIGN.md, the Hybrid look). Color follows Basil's state. */
export default function HudRings({ state, children, size = 300, color }: { state: string; children: React.ReactNode; size?: number; color?: string }) {
  const c = color ?? RING_COLOR[state] ?? RING_COLOR.idle;
  const ticks = Array.from({ length: 72 }, (_, i) => i);
  return (
    <div className="relative flex shrink-0 items-center justify-center" style={{ width: size, height: size }}>
      <svg viewBox="0 0 300 300" className={`pointer-events-none absolute inset-0 transition-[opacity,visibility] duration-700 ${ringsShown(state, !!color) ? "" : "invisible opacity-0"}`} aria-hidden="true">
        <g className="ring-cw">
          {ticks.map((i) => {
            const a = (i / ticks.length) * Math.PI * 2;
            const long = i % 6 === 0;
            const r1 = long ? 134 : 138, r2 = 143;
            return <line key={i} x1={150 + Math.cos(a) * r1} y1={150 + Math.sin(a) * r1} x2={150 + Math.cos(a) * r2} y2={150 + Math.sin(a) * r2}
              stroke={`rgba(${c},${long ? 0.55 : 0.22})`} strokeWidth={long ? 1.6 : 1} />;
          })}
        </g>
        <circle cx="150" cy="150" r="122" fill="none" stroke={`rgba(${c},0.28)`} strokeWidth="1" strokeDasharray="2 7" className="ring-ccw" />
        <circle cx="150" cy="150" r="112" fill="none" stroke={`rgba(${c},0.12)`} strokeWidth="1" />
        <circle cx="150" cy="150" r="128" fill="none" stroke={`rgba(${c},${state === "thinking" ? 0.85 : 0.35})`} strokeWidth="2"
          strokeDasharray="60 744" strokeLinecap="round" className={`ring-cw ${state === "thinking" ? "ring-fast" : ""}`} />
        {/* Tactwell: the ring's one amber accent, at the head of the arc and turning with it */}
        {state !== "offline" && (
          <g className={`ring-cw ${state === "thinking" ? "ring-fast" : ""}`}>
            <circle cx={150 + 128 * Math.cos(60 / 128)} cy={150 + 128 * Math.sin(60 / 128)} r="5" fill={T.amber} />
          </g>
        )}
      </svg>
      {children}
    </div>
  );
}

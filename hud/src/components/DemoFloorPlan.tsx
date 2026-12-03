import { T } from "../tokens";
import { arcPath, DEMO_PLAN, planShapes } from "../demoPlan";

/** The sample floor plan for the synthetic demo: a made-up small house drawn from demoPlan.ts, never the real one.
 *  It takes no props and reads no state, so no device, room name or photo can reach it. It scales with its card,
 *  capped at 560px wide so the desktop side panel doesn't blow it up. */
export default function DemoFloorPlan() {
  const shapes = planShapes(DEMO_PLAN);
  const pad = 6;
  return (
    <section className="deck-card p-5" aria-labelledby="demo-plan-title">
      <h3 id="demo-plan-title" className="section-title text-[15.5px]">Sample floor plan</h3>
      <p className="mt-0.5 text-[12.5px] text-dim">A small sample house. Every room opens off the hall.</p>
      <svg viewBox={`${-pad} ${-pad} ${DEMO_PLAN.width + pad * 2} ${DEMO_PLAN.height + pad * 2}`} className="mt-3 h-auto w-full max-w-[560px]"
        role="img" aria-label="Sample floor plan of a small house. Living, Hall and Bedroom run across the top. Kitchen opens off Living. Living, Bedroom, Bath and Bedroom 2 each have a door into the Hall, and the front door is at the foot of the Hall.">
        {shapes.map((sh, i) => {
          if (sh.kind === "wall") return <line key={i} x1={sh.seg.a.x} y1={sh.seg.a.y} x2={sh.seg.b.x} y2={sh.seg.b.y} stroke={T.glow} strokeWidth={4} strokeLinecap="square" />;
          if (sh.kind === "window") {
            const h = sh.seg.a.y === sh.seg.b.y, o = 2.5;
            return (
              <g key={i} stroke={T.glow} strokeWidth={1.25} strokeOpacity={0.8}>
                <line x1={sh.seg.a.x - (h ? 0 : o)} y1={sh.seg.a.y - (h ? o : 0)} x2={sh.seg.b.x - (h ? 0 : o)} y2={sh.seg.b.y - (h ? o : 0)} />
                <line x1={sh.seg.a.x + (h ? 0 : o)} y1={sh.seg.a.y + (h ? o : 0)} x2={sh.seg.b.x + (h ? 0 : o)} y2={sh.seg.b.y + (h ? o : 0)} />
              </g>
            );
          }
          if (sh.kind === "door-leaf") return <line key={i} x1={sh.seg.a.x} y1={sh.seg.a.y} x2={sh.seg.b.x} y2={sh.seg.b.y} stroke={T.glow} strokeWidth={2} strokeLinecap="round" />;
          if (sh.kind === "door-arc") return <path key={i} d={arcPath(sh)} fill="none" stroke={T.glow} strokeWidth={1.5} strokeOpacity={0.7} />;
          return <text key={i} x={sh.at.x} y={sh.at.y} textAnchor="middle" dominantBaseline="middle" fill={T.text} fontSize={sh.small ? 14 : 16} fontWeight={600}>{sh.text}</text>;
        })}
      </svg>
    </section>
  );
}

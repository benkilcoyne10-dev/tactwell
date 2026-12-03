import { hm } from "../clock";
import { arcControl, fitProjection, planeOn, quadAt, type TripLeg } from "../lib";
import { useData } from "./useData";

const W = 640, H = 220;
const BLUE = "150,200,255";
const clock = (iso: string) => hm(iso);

/** The trip as a map with no tiles: each leg an arc between its airports (coordinates from Basil's own
 * airport table, so nothing about the trip leaves the PC), flown legs solid, the rest dashed, and the plane
 * moving along the current leg with the schedule. */
export default function FlightArc({ version, now }: { version: number; now: Date }) {
  const { data } = useData<{ legs: TripLeg[]; demo: boolean }>("/api/trip/legs", version, 5 * 60000);
  const legs = data?.legs ?? [];
  if (!legs.length) return null;
  const stops = [legs[0].from, ...legs.map((l) => l.to)];
  const proj = fitProjection(stops, W, H, 34);
  const where = planeOn(legs, now.getTime());
  const curves = legs.map((l) => {
    const a = proj(l.from), b = proj(l.to);
    return { a, b, c: arcControl(a, b) };
  });
  const cur = curves[where.leg];
  const plane = where.state === "flying" ? quadAt(cur.a, cur.c, cur.b, where.t)
    : where.state === "landed" ? { x: cur.b[0], y: cur.b[1], deg: 0 }
    : { x: cur.a[0], y: cur.a[1], deg: 0 };
  const caption = where.state === "flying"
    ? `${legs[where.leg].flight || "In the air"} · ${Math.round(where.t * 100)}% to ${legs[where.leg].to.name} · lands ${clock(legs[where.leg].end)}`
    : where.state === "ground" ? `On the ground in ${legs[where.leg].from.name} · next leg ${clock(legs[where.leg].start)}`
    : where.state === "landed" ? `Landed in ${legs[legs.length - 1].to.name}`
    : `${stops.map((s) => s.code).join(" → ")} · departs ${clock(legs[0].start)}`;

  return (
    <div className="relative mt-4 overflow-hidden rounded-2xl border border-white/[0.06] bg-black/20">
      <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full" role="img" aria-label={`Flight map: ${caption}`}>
        <defs>
          <pattern id="fa-grid" width="32" height="32" patternUnits="userSpaceOnUse">
            <path d="M 32 0 L 0 0 0 32" fill="none" stroke="rgba(255,255,255,0.035)" strokeWidth="1" />
          </pattern>
        </defs>
        <rect width={W} height={H} fill="url(#fa-grid)" />
        {curves.map(({ a, b, c }, i) => {
          const d = `M ${a[0]} ${a[1]} Q ${c[0]} ${c[1]} ${b[0]} ${b[1]}`;
          const done = i < where.leg || where.state === "landed";
          const flying = i === where.leg && where.state === "flying";
          return (
            <g key={i}>
              <path d={d} fill="none" stroke={`rgba(${BLUE},0.22)`} strokeWidth={1.6} strokeDasharray={done ? undefined : "5 6"} />
              {(done || flying) && (
                <path d={d} fill="none" stroke={`rgba(${BLUE},0.9)`} strokeWidth={2.2} strokeLinecap="round"
                  pathLength={1} strokeDasharray={`${done ? 1 : where.t} 1`} />
              )}
            </g>
          );
        })}
        {stops.map((s, i) => {
          const [x, y] = proj(s);
          const end = i === 0 || i === stops.length - 1;
          return (
            <g key={s.code + i}>
              <circle cx={x} cy={y} r={end ? 5 : 4} fill="var(--color-ink)" stroke={`rgba(${BLUE},${end ? 0.95 : 0.6})`} strokeWidth={2} />
              <text x={x} y={y + 20} textAnchor="middle" fontSize={13} fontWeight={600} fill="rgba(255,255,255,0.85)">{s.code}</text>
              <text x={x} y={y + 34} textAnchor="middle" fontSize={10.5} fill="rgba(255,255,255,0.4)">{s.name}</text>
            </g>
          );
        })}
        {where.state !== "landed" && (
          <g transform={`translate(${plane.x} ${plane.y}) rotate(${plane.deg})`}>
            <circle r={11} fill={`rgba(${BLUE},0.15)`} className="motion-safe:animate-pulse" />
            {/* a small plane pointing east before rotation */}
            <path d="M 9 0 L -6 -2 L -9 -7 L -11 -7 L -9 -1.5 L -11 0 L -9 1.5 L -11 7 L -9 7 L -6 2 Z" fill={`rgb(${BLUE})`} />
          </g>
        )}
      </svg>
      <div className="flex items-center gap-2 px-3 pb-2.5 text-[12px] text-dim">
        <span className="truncate">{caption}</span>
        {data?.demo && <span className="chip ml-auto px-2 py-0.5 text-[10.5px]">demo calendar</span>}
      </div>
    </div>
  );
}

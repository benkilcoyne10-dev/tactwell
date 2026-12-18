import { hm } from "../clock";
import { useEffect, useMemo, useState } from "react";
import { api, post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { cropStyle, type PhotoRef } from "./homePhotos";
import { motionAt, motionTrail } from "../lib";
import { EMPTY } from "../empty";
import { LIGHT, T } from "../tokens";

type Room = { id: string; name: string; x: number; y: number; w: number; h: number; size?: string; source?: string;
  device_room?: string; notes?: string; kind?: string; photo?: PhotoRef };
type Floor = { id: string; name: string; width: number; depth: number; rooms: Room[] };
type Door = { id: string; name: string; lock?: string; opener?: string; at?: { floor: string; x: number; y: number }[] };
type Layout = { name: string; floors: Floor[]; doors: Door[] & { between?: string[] }[]; facts?: Record<string, string>; adjacent?: [string, string][] };

const COLORS = LIGHT;
const LAMP = LIGHT[0].css;
// CSS reduced-motion rules don't reach SVG <animate>, so those are left out instead
const still = () => globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

function FloorSeg({ layout, current, onPick }: { layout: Layout; current: string; onPick: (id: string) => void }) {
  return (
    <div className="seg ml-auto flex-wrap" role="group" aria-label="Floor">
      {layout.floors.map((f) => (
        <button key={f.id} aria-pressed={f.id === current} data-active={f.id === current} onClick={() => onPick(f.id)}>{f.name}</button>
      ))}
      <button aria-pressed={current === "holo"} data-active={current === "holo"} onClick={() => onPick("holo")} title="Hologram view">3D</button>
    </div>
  );
}

/** Both floors stacked in 3D, slowly turning, lit with each room's live light colour. Pure CSS 3D. */
function Hologram({ layout, basil, onRoom }: { layout: Layout; basil: Basil; onRoom: (r: Room) => void }) {
  const house = basil.state?.house;
  const floors = layout.floors.filter((f) => f.id !== "outside");
  const w = Math.max(...floors.map((f) => f.width));
  const d = Math.max(...floors.map((f) => f.depth));
  const night = house?.mode === "night";
  const fade = Object.fromEntries(motionTrail(Object.entries(house?.rooms ?? {})
    .map(([id, r]) => ({ id, motion: r.motion, last_motion: r.last_motion })), Date.now() / 1000).map((s) => [s.id, s.strength]));
  return (
    <div className="relative mx-auto h-[360px] w-full overflow-hidden rounded-xl"
      style={{ perspective: "1100px" }}>
      <div className="hud-grid pointer-events-none absolute inset-0 opacity-60" />
      <div className="holo-spin absolute left-1/2 top-1/2" style={{ width: 300, height: (300 * d) / w, marginLeft: -150, marginTop: -((300 * d) / w) / 2 - 30, transformStyle: "preserve-3d" }}>
        {floors.map((floor, level) => (
          <div key={floor.id} className="absolute inset-0" style={{ transform: `translateZ(${level * 92}px)`, transformStyle: "preserve-3d" }}>
            <svg viewBox={`-0.5 -0.5 ${floor.width + 1} ${floor.depth + 1}`} className="absolute inset-0 h-full w-full overflow-visible">
              <rect x={-0.3} y={-0.3} width={floor.width + 0.6} height={floor.depth + 0.6} fill="rgba(134,214,176,0.035)"
                stroke="rgba(134,214,176,0.45)" strokeWidth="0.12" />
              {floor.rooms.map((room) => {
                const live = room.device_room ? house?.rooms[room.device_room] : undefined;
                const lit = !!live?.light.on;
                const css = COLORS.find((c) => c.key === live?.light.color)?.css ?? LAMP;
                return (
                  <g key={room.id} onClick={() => onRoom(room)} style={{ cursor: "pointer" }}>
                    <rect x={room.x + 0.15} y={room.y + 0.15} width={room.w - 0.3} height={room.h - 0.3} rx="0.3"
                      fill={lit ? css : "rgba(134,214,176,0.04)"} fillOpacity={lit ? 0.25 + (live?.light.brightness ?? 80) / 300 : 1}
                      stroke={live?.motion ? "var(--color-warn)" : "rgba(134,214,176,0.7)"} strokeWidth={live?.motion ? 0.25 : 0.1}>
                      {live?.motion && !still() && <animate attributeName="stroke-opacity" values="1;0.2;1" dur="1.4s" repeatCount="indefinite" />}
                    </rect>
                    {!live?.motion && room.device_room && (fade[room.device_room] ?? 0) > 0 && (
                      <rect x={room.x + 0.15} y={room.y + 0.15} width={room.w - 0.3} height={room.h - 0.3} rx="0.3" fill="none"
                        stroke="var(--color-warn)" strokeWidth={0.18} strokeOpacity={fade[room.device_room]} pointerEvents="none" />
                    )}
                    {live?.temp_f !== undefined && (
                      <text x={room.x + room.w / 2} y={room.y + room.h / 2 + 1.1} textAnchor="middle" fontSize="0.7" fill={T.sky}>
                        {Math.round(live.temp_f)}°
                      </text>
                    )}
                    <text x={room.x + room.w / 2} y={room.y + room.h / 2} textAnchor="middle" dominantBaseline="middle"
                      fontSize={Math.min(1.1, room.w / Math.max(room.name.length * 0.6, 1))} fill="rgba(220,255,230,0.85)">{room.name}</text>
                  </g>
                );
              })}
            </svg>
            <span className="absolute -left-2 top-0 -translate-x-full whitespace-nowrap text-[12px] font-semibold text-glow/70">
              {floor.name}
            </span>
          </div>
        ))}
        {/* light beams between floors at the corners: the "projector" look */}
        {[[0, 0], [1, 0], [0, 1], [1, 1]].map(([x, y], i) => (
          <div key={i} className="absolute" style={{
            left: `${x * 100}%`, top: `${y * 100}%`, width: 1, height: 92 * (floors.length - 1),
            transform: "rotateX(-90deg)", transformOrigin: "top", background: "linear-gradient(rgba(134,214,176,0.5), rgba(134,214,176,0.1))",
          }} />
        ))}
      </div>
      <div className="absolute bottom-3 left-3 text-[12px] font-semibold text-faint">
        {night ? "night mode" : `${house?.mode ?? ""} mode`} · {Object.values(house?.rooms ?? {}).filter((r) => r.light.on).length} lights on
      </div>
    </div>
  );
}

/** Side sheet for one room: light with brightness and colour, motion, what it connects to. */
function RoomSheet({ room, layout, basil, onClose }: { room: Room; layout: Layout; basil: Basil; onClose: () => void }) {
  const live = room.device_room ? basil.state?.house.rooms[room.device_room] : undefined;
  const [level, setLevel] = useState(live?.light.brightness ?? 80);
  useEffect(() => { if (live) setLevel(live.light.brightness); }, [live?.light.brightness]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const device = (json: Record<string, unknown>) => void post("/api/device", json).then(() => basil.refresh());
  const names = Object.fromEntries(layout.floors.flatMap((f) => f.rooms.map((r) => [r.id, r.name])));
  const next = (layout.adjacent ?? []).filter(([a, b]) => a === room.id || b === room.id).map(([a, b]) => names[a === room.id ? b : a] ?? (a === room.id ? b : a));
  const doors = (layout.doors as (Door & { between?: string[] })[]).filter((d) => d.between?.includes(room.id));
  const sim = basil.state?.hardware === "simulator";

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/30 backdrop-blur-[2px] animate-rise" onClick={onClose}>
      <aside className="flex h-full w-full max-w-sm flex-col gap-5 overflow-y-auto border-l border-edge-strong bg-panel p-6 shadow-2xl"
        onClick={(e) => e.stopPropagation()} role="dialog" aria-label={room.name}>
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <div className="font-[family-name:var(--font-display)] text-xl font-semibold tracking-tight">{room.name}</div>
            <div className="mt-1 text-xs text-faint">
              {room.size ? `${room.size} ft` : `about ${room.w} × ${room.h} ft`}{room.source === "guess" ? " · layout guessed" : " · size from the listing"}
            </div>
          </div>
          <button className="btn-ghost px-2" onClick={onClose} aria-label="Close"><Icon name="close" size={16} /></button>
        </div>
        {room.photo && (
          <div className="relative aspect-[16/10] w-full overflow-hidden rounded-xl border border-edge" style={cropStyle(room.photo)}
            role="img" aria-label={`Photo of the ${room.name.toLowerCase()}`}>
            <span className="absolute bottom-2 left-2 rounded-md bg-ink/85 px-1.5 py-0.5 text-[10px] text-dim">Listing photo</span>
          </div>
        )}
        {room.notes && <p className="text-sm leading-relaxed text-dim">{room.notes}</p>}

        {live ? (
          <>
            {live.no_light ? (
              <section className="panel-flat flex items-center gap-3">
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-ink text-faint"><Icon name="bulb" size={18} /></span>
                <div className="flex-1 text-sm text-dim">No bulb here yet.</div>
              </section>
            ) : <section className="panel-flat space-y-4">
              <div className="flex items-center gap-3">
                <span className={`flex h-9 w-9 items-center justify-center rounded-xl ${live.light.on ? "bg-warm/15 text-warm" : "bg-ink text-faint"}`}><Icon name="bulb" size={18} /></span>
                <div className="flex-1">
                  <div className="text-sm font-medium">Light</div>
                  <div className="text-xs text-dim">{live.light.on ? `${live.light.brightness}% · ${live.light.color}` : "Off"}</div>
                </div>
                <button className="switch switch-warm" role="switch" aria-checked={live.light.on} data-on={live.light.on} aria-label="Light"
                  onClick={() => device({ kind: "light", room: room.device_room, on: !live.light.on })} />
              </div>
              <label className="block">
                <span className="mb-1.5 flex justify-between text-xs text-dim"><span>Brightness</span><span>{level}%</span></span>
                <input type="range" min={1} max={100} value={level} className="w-full accent-[var(--color-warm)]"
                  onChange={(e) => setLevel(Number(e.target.value))}
                  onPointerUp={() => device({ kind: "light", room: room.device_room, on: true, brightness: level })}
                  onKeyUp={() => device({ kind: "light", room: room.device_room, on: true, brightness: level })} />
              </label>
              <div>
                <div className="mb-2 text-xs text-dim">Colour</div>
                <div className="flex flex-wrap gap-2">
                  {COLORS.map((c) => (
                    <button key={c.key} title={c.key} aria-label={c.key}
                      onClick={() => device({ kind: "light", room: room.device_room, on: true, color: c.key })}
                      className={`h-7 w-7 rounded-full border-2 transition-transform hover:scale-110 ${live.light.color === c.key && live.light.on ? "border-text" : "border-transparent"}`}
                      style={{ background: c.css, boxShadow: live.light.color === c.key && live.light.on ? `0 0 14px ${c.css}` : undefined }} />
                  ))}
                </div>
                <p className="mt-2 text-[11px] text-faint">Real bulbs may only do warm, white and daylight.</p>
              </div>
            </section>}
            <section className="panel-flat flex items-center gap-3">
              <span className={`flex h-9 w-9 items-center justify-center rounded-xl ${live.motion ? "bg-warn/15 text-warn" : "bg-ink text-faint"}`}><Icon name="walk" size={18} /></span>
              <div className="flex-1">
                <div className="text-sm font-medium">Motion</div>
                <div className="text-xs text-dim">{live.motion ? "Someone's here now" : motionAt(live.last_motion) ? `Last seen ${hm(motionAt(live.last_motion)! * 1000)}` : EMPTY.motion()}</div>
              </div>
              {sim && <button className="btn py-1 text-xs" onClick={() => device({ kind: "motion", room: room.device_room, active: !live.motion })}>Simulate</button>}
            </section>
          </>
        ) : (
          <p className="panel-flat text-sm text-dim">No devices in this room yet. Once Home Assistant is set up, map them in config/ha_entities.json.</p>
        )}

        {(next.length > 0 || doors.length > 0) && (
          <section className="space-y-2 text-sm">
            {next.length > 0 && <div><span className="label">Connects to</span><div className="mt-1.5 flex flex-wrap gap-1.5">{next.map((n) => <span key={n} className="chip">{n}</span>)}</div></div>}
            {doors.length > 0 && <div><span className="label">Doors</span><div className="mt-1.5 flex flex-wrap gap-1.5">{doors.map((d) => <span key={d.id} className="chip">{d.name}</span>)}</div></div>}
          </section>
        )}
      </aside>
    </div>
  );
}

const PAD = 2.5; // feet of margin around the drawing

/** A to-scale map of the real house with live lights, motion, locks and the garage on top. */
export default function HomeMap({ basil }: { basil: Basil }) {
  const [layout, setLayout] = useState<Layout | null | undefined>(undefined);
  const [floorId, setFloorId] = useState("main");
  const [hover, setHover] = useState<Room | null>(null);
  const [selected, setSelected] = useState<Room | null>(null);
  const [nowS, setNowS] = useState(() => Date.now() / 1000);
  useEffect(() => { // trails fade with time, not only when the house changes
    const id = window.setInterval(() => setNowS(Date.now() / 1000), 20000);
    return () => window.clearInterval(id);
  }, []);
  const house = basil.state?.house;

  useEffect(() => {
    api<{ layout: Layout | null }>("/api/home/layout").then((r) => setLayout(r.layout)).catch(() => setLayout(null));
  }, []);

  const holo = floorId === "holo";
  const floor = useMemo(() => layout?.floors.find((f) => f.id === floorId) ?? layout?.floors[0], [layout, floorId]);
  if (layout === undefined) return null;
  if (!layout || !floor) return null;
  if (holo) {
    return (
      <div className="panel">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <div>
            <div className="title">{layout.name}</div>
            <div className="text-xs text-faint">Hologram: both floors, live. Tap a room.</div>
          </div>
          <FloorSeg layout={layout} current="holo" onPick={setFloorId} />
        </div>
        <Hologram layout={layout} basil={basil} onRoom={setSelected} />
        {selected && <RoomSheet room={selected} layout={layout} basil={basil} onClose={() => setSelected(null)} />}
      </div>
    );
  }

  const device = (json: Record<string, unknown>) => void post("/api/device", json).then(() => basil.refresh());
  // the motion trail on this floor: rooms walked through in the last 15 minutes, oldest first, fading out
  const roomOf = (id: string) => floor.rooms.find((r) => r.device_room === id && r.kind !== "building");
  const trail = motionTrail(Object.entries(house?.rooms ?? {}).map(([id, r]) => ({ id, motion: r.motion, last_motion: r.last_motion })),
    nowS).filter((s) => roomOf(s.id));
  const fade = Object.fromEntries(trail.map((s) => [s.id, s.strength]));
  const centre = (r: Room) => ({ x: r.x + r.w / 2, y: r.y + r.h / 2 });
  const vw = floor.width + PAD * 2;
  const vh = floor.depth + PAD * 2 + 2;
  const doors = layout.doors.flatMap((d) => (d.at ?? []).filter((a) => a.floor === floor.id).map((a) => ({ ...d, ...a })));
  const info = hover ?? null;

  return (
    <div className="panel">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div>
          <div className="title">{layout.name}</div>
          <div className="text-xs text-faint">To scale. Sizes from the listing, positions approximate.</div>
        </div>
        <FloorSeg layout={layout} current={floor.id} onPick={setFloorId} />
      </div>

      <svg viewBox={`${-PAD} ${-PAD - 2} ${vw} ${vh}`} className="w-full" style={{ maxHeight: 420 }} role="img" aria-label={`${floor.name} map`}>
        <defs>
          <pattern id="hatch" width="1.2" height="1.2" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="1.2" stroke="rgba(255,255,255,0.05)" strokeWidth="0.5" />
          </pattern>
          <radialGradient id="lamp">
            <stop offset="0" stopColor="rgba(240,211,154,0.55)" />
            <stop offset="1" stopColor="rgba(240,211,154,0.06)" />
          </radialGradient>
          {/* holographic line art: each wall carries a soft glow of its own colour */}
          <filter id="holo-glow" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="0.28" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
        </defs>
        {/* street edge */}
        <line x1={-PAD} x2={floor.width + PAD} y1={-1.2} y2={-1.2} stroke="rgba(255,255,255,0.08)" strokeWidth="0.15" strokeDasharray="0.8 0.6" />
        <text x={floor.width / 2} y={-1.7} textAnchor="middle" fontSize="0.9" fill="var(--color-faint)" letterSpacing="0.2">STREET</text>

        {floor.rooms.map((room) => {
          const live = room.device_room ? house?.rooms[room.device_room] : undefined;
          const lit = !!live?.light.on;
          const motion = !!live?.motion;
          const building = room.kind === "building";
          const guess = room.source === "guess";
          return (
            <g key={room.id} onMouseEnter={() => setHover(room)} onMouseLeave={() => setHover(null)}
              onClick={() => (room.kind !== "building" || room.photo) && setSelected(room)}
              style={{ cursor: room.kind === "building" && !room.photo ? "default" : "pointer" }}>
              <rect x={room.x} y={room.y} width={room.w} height={room.h} rx="0.4"
                fill={building ? "url(#hatch)" : lit ? (COLORS.find((c) => c.key === live?.light.color)?.css ?? LAMP) : "rgba(134,214,176,0.025)"}
                fillOpacity={lit ? 0.08 + (live?.light.brightness ?? 80) / 450 : 1}
                stroke={motion ? "var(--color-warn)" : lit ? "rgba(240,211,154,0.7)" : building ? "var(--color-edge-strong)" : "rgba(134,214,176,0.55)"}
                filter={building ? undefined : "url(#holo-glow)"}
                strokeWidth={motion ? 0.3 : 0.16} strokeDasharray={guess && !building ? "0.6 0.35" : undefined} />
              {/* someone was here in the last 15 minutes: a warm wash that fades as the minutes pass */}
              {!motion && room.device_room && (fade[room.device_room] ?? 0) > 0 && (
                <rect x={room.x} y={room.y} width={room.w} height={room.h} rx="0.4" fill="var(--color-warn)"
                  fillOpacity={0.14 * fade[room.device_room]} pointerEvents="none" />
              )}
              {live?.temp_f !== undefined && (
                <text x={room.x + 0.7} y={room.y + room.h - 0.6} fontSize="0.72" fill={T.sky} fontFamily="var(--font-mono, monospace)">
                  {Math.round(live.temp_f)}°
                </text>
              )}
              {motion && <rect x={room.x} y={room.y} width={room.w} height={room.h} rx="0.4" fill="none" stroke="var(--color-warn)" strokeWidth="0.3" opacity="0.6">
                {!still() && <animate attributeName="opacity" values="0.8;0.15;0.8" dur="1.6s" repeatCount="indefinite" />}
              </rect>}
              <text x={room.x + room.w / 2} y={room.y + room.h / 2 - (room.size ? 0.35 : 0)} textAnchor="middle" dominantBaseline="middle"
                fontSize={Math.min(1.1, room.w / Math.max(room.name.length * 0.6, 1))} fill={building ? "var(--color-faint)" : "var(--color-text)"} fontWeight="500">
                {room.name}
              </text>
              {room.size && (
                <text x={room.x + room.w / 2} y={room.y + room.h / 2 + 1.05} textAnchor="middle" fontSize="0.75" fill="var(--color-dim)">{room.size} ft</text>
              )}
              {live && (
                <circle cx={room.x + room.w - 1.1} cy={room.y + 1.1} r="0.45" fill={lit ? "var(--color-warm)" : "var(--color-faint)"}>
                  {lit && !still() && <animate attributeName="r" values="0.45;0.55;0.45" dur="3s" repeatCount="indefinite" />}
                </circle>
              )}
            </g>
          );
        })}

        {/* the motion trail: the path through the house, brightest where someone is now */}
        {trail.slice(1).map((s, i) => {
          const a = roomOf(trail[i].id), b = roomOf(s.id);
          if (!a || !b || a === b) return null;
          const p = centre(a), q = centre(b);
          return (
            <line key={`trail-${trail[i].id}-${s.id}`} x1={p.x} y1={p.y} x2={q.x} y2={q.y} stroke="var(--color-warn)"
              strokeWidth="0.22" strokeLinecap="round" strokeDasharray="0.5 0.45" opacity={0.25 + 0.6 * s.strength}
              pointerEvents="none" filter="url(#holo-glow)" />
          );
        })}
        {trail.map((s) => {
          const r = roomOf(s.id);
          if (!r) return null;
          const c = centre(r);
          return <circle key={`dot-${s.id}`} cx={c.x} cy={c.y + 1.6} r={0.22 + 0.2 * s.strength} fill="var(--color-warn)"
            opacity={0.3 + 0.7 * s.strength} pointerEvents="none" />;
        })}

        {doors.map((d) => {
          const lock = d.lock ? house?.locks[d.lock] : undefined;
          const garage = d.opener === "garage" && house?.garage.available !== false ? house?.garage : undefined;
          const alert = lock?.locked === false || garage?.open === true;
          const shut = lock?.locked === true || garage?.open === false;
          const color = lock || garage ? (alert ? "var(--color-bad)" : shut ? "var(--color-glow)" : "var(--color-warn)") : "var(--color-dim)";
          return (
            <g key={`${d.id}-${d.x}-${d.y}`}
              onClick={() => lock ? device({ kind: "lock", door: d.lock, locked: lock.locked !== true }) : garage ? device({ kind: "garage", open: garage.open === false }) : undefined}
              style={{ cursor: lock || garage ? "pointer" : "default" }}>
              <title>{d.name}{lock || garage ? `: ${shut ? (lock ? "locked" : "closed") : alert ? (lock ? "unlocked" : "open") : "unknown"}` : ""}</title>
              <rect x={d.x - 1.1} y={d.y - 0.3} width="2.2" height="0.6" rx="0.3" fill={color} opacity={lock || garage ? 0.95 : 0.6} />
              {(lock || garage) && <circle cx={d.x} cy={d.y} r="0.9" fill="none" stroke={color} strokeWidth="0.12" opacity="0.5" />}
            </g>
          );
        })}
      </svg>
      {selected && <RoomSheet room={selected} layout={layout} basil={basil} onClose={() => setSelected(null)} />}

      <div className="mt-3 flex min-h-[38px] flex-wrap items-center gap-x-4 gap-y-1 text-xs text-dim">
        {info ? (
          <span><span className="text-text">{info.name}</span>{info.size ? ` · ${info.size} ft` : ""}{info.notes ? ` · ${info.notes}` : ""}
            {info.source === "guess" ? " · position and size guessed" : ""}</span>
        ) : (
          <>
            <span className="flex items-center gap-1.5"><span className="dot bg-warm" /> light on (tap a room for details)</span>
            <span className="flex items-center gap-1.5"><span className="dot bg-warn" /> motion</span>
            <span className="flex items-center gap-1.5"><span className="inline-block h-1.5 w-3 rounded-md bg-glow" /> locked / closed (tap to change)</span>
            <span className="flex items-center gap-1.5"><Icon name="spark" size={12} /> dashed = guessed layout</span>
          </>
        )}
      </div>
    </div>
  );
}

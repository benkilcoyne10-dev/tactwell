import { NAME } from "../brand";
import { useEffect, useId, useRef, type RefObject } from "react";
import { orbEnergy, thinkingSpeed, type OrbMode } from "../lib";
import { moodTint, type MoodLike } from "../ambience";
import { LEAF, T } from "../tokens";

export type OrbState = OrbMode;

/** Halo colour per state. The leaf itself stays basil green (grey when offline). */
const HALO: Record<OrbState, [number, number, number]> = {
  idle: [126, 159, 217], // cobalt (Tactwell, Dec 2)
  listening: [242, 134, 122],
  thinking: [150, 200, 255],
  speaking: [240, 211, 154],
  offline: [110, 120, 115],
};

/** Leaf outline in unit space: tip at (0,-1), base at (0,0.62). Slight asymmetry reads as natural. */
function leafPath(g: CanvasRenderingContext2D, L: number) {
  g.beginPath();
  g.moveTo(0, 0.62 * L);
  g.bezierCurveTo(0.62 * L, 0.55 * L, 0.66 * L, -0.38 * L, 0.04 * L, -1 * L);
  g.bezierCurveTo(-0.6 * L, -0.4 * L, -0.6 * L, 0.52 * L, 0, 0.62 * L);
  g.closePath();
}

/** Point along the midrib, s in 0 (base) .. 1 (tip). */
function rib(s: number, L: number): [number, number] {
  const y = 0.62 * L - s * 1.6 * L;
  const x = Math.sin(s * Math.PI) * 0.035 * L;
  return [x, y];
}

/**
 * Basil's presence: a basil leaf drawn on canvas. It sways gently when idle, its veins light up
 * while thinking, it rustles with the voice while speaking, and trembles with the mic while
 * listening. `level` is a ref to a 0..1 mic level so it reacts without re-rendering React.
 * While idle, the halo takes a faint tint of Basil's mood (`mood`); listening, thinking and speaking keep theirs.
 */
export default function Orb({ state, level, speech, tools = 0, size = 88, mood }: {
  state: OrbState; level?: RefObject<number>; speech?: RefObject<number>; tools?: number; size?: number;
  mood?: MoodLike;
}) {
  const ref = useRef<HTMLCanvasElement | null>(null);
  const stateRef = useRef(state);
  stateRef.current = state;
  const toolsRef = useRef(tools);
  toolsRef.current = tools;
  const moodRef = useRef(mood);
  moodRef.current = mood;

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const g = canvas.getContext("2d");
    if (!g) return;
    const dpr = Math.min(devicePixelRatio || 1, 2);
    canvas.width = size * dpr;
    canvas.height = size * dpr;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let halo = [...HALO[stateRef.current]];
    let energy = 0;
    let grey = stateRef.current === "offline" ? 1 : 0;
    let frame = 0;

    const draw = (now: number) => {
      const st = stateRef.current;
      const target = st === "idle" ? moodTint(HALO.idle, moodRef.current) : HALO[st];
      halo = reduce ? [...target] : halo.map((c, i) => c + (target[i] - c) * 0.08);
      grey += ((st === "offline" ? 1 : 0) - grey) * 0.06;
      const t = reduce ? 0 : now / 1000;
      const nTools = toolsRef.current;
      const want = orbEnergy(st, { mic: level?.current ?? 0, speech: speech?.current ?? 0, tools: nTools, t });
      energy += (want - energy) * 0.15;

      const w = canvas.width;
      const c = w / 2;
      const L = w * 0.36;
      const [hr, hg, hb] = halo.map(Math.round);
      g.clearRect(0, 0, w, w);

      // halo
      const glow = g.createRadialGradient(c, c, L * 0.2, c, c, w * 0.5);
      glow.addColorStop(0, `rgba(${hr},${hg},${hb},${0.2 + energy * 0.3})`);
      glow.addColorStop(1, `rgba(${hr},${hg},${hb},0)`);
      g.fillStyle = glow;
      g.fillRect(0, 0, w, w);

      // listening: ripples spread outward with the user's voice (a single steady ring with reduced motion)
      if (st === "listening") {
        const rings = reduce ? [0.5] : [0, 1 / 3, 2 / 3].map((o) => (t * 0.8 + o) % 1);
        for (const p of rings) {
          const r = L * (0.75 + p * 0.55);
          g.strokeStyle = `rgba(${hr},${hg},${hb},${(reduce ? 0.35 : (1 - p) * 0.45) * (0.4 + energy)})`;
          g.lineWidth = Math.max(1, L * 0.02 * (1 + energy));
          g.beginPath();
          g.arc(c, c, r, 0, Math.PI * 2);
          g.stroke();
        }
      }

      // pose: a gentle sway, plus a rustle driven by voice or mic energy
      const sway = Math.sin(t * 0.9) * 0.05 + Math.sin(t * 2.3) * 0.015;
      const rustle = (st === "listening" || st === "speaking") ? Math.sin(t * 23) * energy * 0.05 : 0;
      const breathe = reduce ? 1 : 1 + Math.sin(t * 1.4) * 0.015 + energy * 0.06;
      g.save();
      g.translate(c, c + L * 0.18);
      g.rotate(-0.5 + sway + rustle);
      g.scale(breathe, breathe);

      // stem
      g.strokeStyle = mix([86, 140, 84], grey, 0.85);
      g.lineWidth = L * 0.06;
      g.lineCap = "round";
      g.beginPath();
      g.moveTo(0, 0.6 * L);
      g.quadraticCurveTo(-0.03 * L, 0.78 * L, -0.1 * L, 0.92 * L);
      g.stroke();

      // leaf body: deep green at the edges, bright where light catches the cupped middle
      leafPath(g, L);
      const body = g.createLinearGradient(-0.6 * L, 0.5 * L, 0.5 * L, -0.9 * L);
      body.addColorStop(0, mix([22, 92, 48], grey));
      body.addColorStop(0.45, mix([52, 160, 82], grey));
      body.addColorStop(1, mix([126, 216, 120], grey));
      g.fillStyle = body;
      g.shadowColor = `rgba(${hr},${hg},${hb},${0.35 + energy * 0.4})`;
      g.shadowBlur = L * (0.25 + energy * 0.35);
      g.fill();
      g.shadowBlur = 0;

      // glossy sheen on one half (basil leaves are shiny)
      g.save();
      leafPath(g, L);
      g.clip();
      const sheen = g.createRadialGradient(0.18 * L, -0.35 * L, 0, 0.18 * L, -0.35 * L, 0.75 * L);
      sheen.addColorStop(0, "rgba(255,255,255,0.32)");
      sheen.addColorStop(0.5, "rgba(255,255,255,0.06)");
      sheen.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = sheen;
      g.fillRect(-L, -1.1 * L, 2 * L, 1.8 * L);
      // a darker fold along the midrib gives the leaf its cupped shape
      const fold = g.createLinearGradient(-0.1 * L, 0, 0.1 * L, 0);
      fold.addColorStop(0, "rgba(0,40,20,0)");
      fold.addColorStop(0.5, "rgba(0,40,20,0.22)");
      fold.addColorStop(1, "rgba(0,40,20,0)");
      g.fillStyle = fold;
      g.fillRect(-0.12 * L, -1 * L, 0.24 * L, 1.65 * L);
      g.restore();

      // veins: midrib plus four pairs; while thinking a pulse travels up and lights them in turn
      // more tools in flight run the pulse faster; with reduced motion every vein glows steadily instead
      const pulse = st === "thinking" && !reduce ? (t * thinkingSpeed(nTools)) % 1.25 : -1;
      const steady = st === "thinking" && reduce ? 0.5 : 0;
      const veinBase = 0.28 + energy * 0.15;
      g.lineCap = "round";
      g.strokeStyle = `rgba(220,255,225,${veinBase + 0.1})`;
      g.lineWidth = L * 0.028;
      g.beginPath();
      for (let i = 0; i <= 24; i++) {
        const [x, y] = rib((i / 24) * 0.97, L);
        if (i) g.lineTo(x, y);
        else g.moveTo(x, y);
      }
      g.stroke();
      const veins = [0.16, 0.34, 0.52, 0.7];
      veins.forEach((s, k) => {
        const lit = pulse >= 0 ? Math.max(0, 1 - Math.abs(pulse - s) * 5) : steady;
        g.strokeStyle = `rgba(${lit ? "190,230,255" : "220,255,225"},${veinBase + lit * 0.6})`;
        g.lineWidth = L * (0.018 + lit * 0.012);
        const [x0, y0] = rib(s, L);
        const reach = 0.44 - k * 0.07;
        for (const side of [1, -1]) {
          g.beginPath();
          g.moveTo(x0, y0);
          g.quadraticCurveTo(x0 + side * reach * 0.55 * L, y0 - 0.06 * L, x0 + side * reach * L, y0 - (0.28 - k * 0.02) * L);
          g.stroke();
        }
      });

      // thinking pulse: a bright bead travelling up the midrib
      if (pulse >= 0 && pulse <= 1) {
        const [px, py] = rib(pulse, L);
        const bead = g.createRadialGradient(px, py, 0, px, py, L * 0.16);
        bead.addColorStop(0, "rgba(220,240,255,0.95)");
        bead.addColorStop(1, "rgba(150,200,255,0)");
        g.fillStyle = bead;
        g.beginPath();
        g.arc(px, py, L * 0.16, 0, Math.PI * 2);
        g.fill();
      }

      // edge highlight
      leafPath(g, L);
      g.strokeStyle = `rgba(200,255,210,${0.16 + energy * 0.2})`;
      g.lineWidth = L * 0.015;
      g.stroke();
      g.restore();

      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [size, level, speech]);

  const label = state === "thinking" && tools > 1 ? `${NAME} is thinking (${tools} tools running)` : `${NAME} is ${state}`;
  return <canvas ref={ref} style={{ width: size, height: size }} className="shrink-0" aria-label={label} role="img" />;
}

/** Blend a colour toward grey by `amount` (0..1) and return an rgb() string. */
function mix(rgb: [number, number, number], amount: number, alpha = 1): string {
  const avg = (rgb[0] + rgb[1] + rgb[2]) / 3;
  const [r, g, b] = rgb.map((v) => Math.round(v + (avg - v) * amount));
  return alpha === 1 ? `rgb(${r},${g},${b})` : `rgba(${r},${g},${b},${alpha})`;
}

/** Static leaf mark for the logo, avatars and favicon. */
export function LeafMark({ size = 24, className = "" }: { size?: number; className?: string }) {
  // Each leaf needs its own gradient id: with a shared id, a leaf whose first copy sits in a hidden
  // element (the desktop sidebar on a phone) renders without its fill in Chrome.
  const gid = `basil-leaf-${useId().replace(/:/g, "")}`;
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" className={className} aria-hidden="true">
      <defs>
        <linearGradient id={gid} x1="6" y1="26" x2="24" y2="4" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor={LEAF.deep} />
          <stop offset=".5" stopColor={LEAF.mid} />
          <stop offset="1" stopColor={LEAF.light} />
        </linearGradient>
      </defs>
      <g transform="rotate(-28 16 16)">
        <path d="M16 25.5 C15.6 27.2 14.8 28.6 13.6 29.6" stroke={LEAF.stem} strokeWidth="1.6" strokeLinecap="round" fill="none" />
        <path d="M16 25.5 C25 24.5 25.6 11 16.6 2.5 C8 10.8 8 24.5 16 25.5 Z" fill={`url(#${gid})`} />
        <path d="M16 25 C16.6 18 16.6 10 16.5 4" stroke="rgba(225,255,228,.65)" strokeWidth=".9" fill="none" strokeLinecap="round" />
        <path d="M16.2 20 Q19 19 21.4 16.4 M16.2 20 Q13.4 19 11 16.4 M16.4 14.5 Q18.8 13.6 20.6 11 M16.4 14.5 Q14 13.6 12.2 11"
          stroke="rgba(225,255,228,.45)" strokeWidth=".7" fill="none" strokeLinecap="round" />
        <path d="M16.6 4.5 C21 9 22 14 21 18" stroke="rgba(255,255,255,.35)" strokeWidth=".8" fill="none" strokeLinecap="round" />
      </g>
    </svg>
  );
}

const MARK_RING = 2 * Math.PI * 10.9;

/** Basil's app icon (HUD 2.0 "The mark"): the leaf on a deep tile lit from above in basil, inside a thin ring with a
 *  bright arc. The same drawing as public/favicon.svg and the phone icons (scripts/make_icons.py). `arc` is how much
 *  of the ring is lit (the icon's own 0.72 by default); the start-up animation fills it as systems check in. */
export function AppMark({ size = 28, arc = 0.72, className = "" }: { size?: number; arc?: number; className?: string }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" className={className} aria-hidden="true">
      <defs>
        <linearGradient id={`am-b${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={LEAF.tile} />
          <stop offset="1" stopColor={T.ink} />
        </linearGradient>
        <radialGradient id={`am-g${id}`} cx="16" cy="3" r="17" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor={T.glow} stopOpacity=".36" />
          <stop offset="1" stopColor={T.glow} stopOpacity="0" />
        </radialGradient>
        <linearGradient id={`am-l${id}`} x1="6" y1="26" x2="24" y2="4" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor={LEAF.deep} />
          <stop offset=".5" stopColor={LEAF.mid} />
          <stop offset="1" stopColor={LEAF.light} />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="7.2" fill={`url(#am-b${id})`} />
      <rect width="32" height="32" rx="7.2" fill={`url(#am-g${id})`} />
      <circle cx="16" cy="16" r="10.9" fill="none" stroke={T.glow} strokeOpacity=".16" strokeWidth=".55" />
      <circle cx="16" cy="16" r="10.9" fill="none" stroke={T.glow} strokeOpacity=".85" strokeWidth=".8" strokeLinecap="round"
        strokeDasharray={`${MARK_RING * Math.max(0.001, Math.min(1, arc))} ${MARK_RING}`} transform="rotate(-90 16 16)"
        className="transition-[stroke-dasharray] duration-200" />
      <g transform="translate(16 16.4) scale(.6) translate(-16 -16) rotate(-28 16 16)">
        <path d="M16 25.5 C15.6 27.2 14.8 28.6 13.6 29.6" stroke={LEAF.stem} strokeWidth="1.6" strokeLinecap="round" fill="none" />
        <path d="M16 25.5 C25 24.5 25.6 11 16.6 2.5 C8 10.8 8 24.5 16 25.5 Z" fill={`url(#am-l${id})`} />
        <path d="M16 25 C16.6 18 16.6 10 16.5 4" stroke="rgba(225,255,228,.65)" strokeWidth=".9" fill="none" strokeLinecap="round" />
      </g>
    </svg>
  );
}

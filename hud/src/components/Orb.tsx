import { NAME } from "../brand";
import { useEffect, useId, useRef, type RefObject } from "react";
import { orbEnergy, thinkingSpeed, type OrbMode } from "../lib";
import { moodTint, type MoodLike } from "../ambience";
import { LEAF, T } from "../tokens";
import { approach, settleSway } from "../motion";
import Avatar from "./Avatar";
import TactwellMark from "./TactwellMark";

export type OrbState = OrbMode;

/** Halo colour per state. The face in the middle keeps its own colours (grey when offline). */
const HALO: Record<OrbState, [number, number, number]> = {
  idle: [126, 159, 217], // cobalt (Tactwell)
  listening: [242, 134, 122],
  thinking: [150, 200, 255],
  speaking: [240, 211, 154],
  offline: [110, 120, 115],
};

/**
 * The assistant's presence: the picked face (the product's mark unless another was chosen) inside a halo drawn on
 * canvas. It breathes when idle, ripples with the mic while listening, swells with the voice while speaking and
 * carries a turning arc while thinking. `level` is a ref to a 0..1 mic level so it reacts without re-rendering React.
 * While idle, the halo takes a faint tint of the assistant's mood (`mood`); the other states keep theirs.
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
  const face = useRef<HTMLSpanElement | null>(null);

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
    let listen = stateRef.current === "listening" ? 1 : 0;
    let think = stateRef.current === "thinking" ? 1 : 0;

    let was = stateRef.current;
    let lean = 0;
    let quietAt = -Infinity;

    const draw = (now: number) => {
      // an empty room holds the last frame (Ambient's .still)
      if (canvas.closest(".still")) { frame = requestAnimationFrame(draw); return; }
      const st = stateRef.current;
      if (st !== was) {
        if (st === "idle" && (was === "speaking" || was === "thinking")) quietAt = now;
        was = st;
      }
      const target = st === "idle" ? moodTint(HALO.idle, moodRef.current) : HALO[st];
      halo = reduce ? [...target] : halo.map((c, i) => c + (target[i] - c) * 0.08);
      grey += ((st === "offline" ? 1 : 0) - grey) * 0.06;
      const t = reduce ? 0 : now / 1000;
      const nTools = toolsRef.current;
      const want = orbEnergy(st, { mic: level?.current ?? 0, speech: speech?.current ?? 0, tools: nTools, t });
      energy += (want - energy) * 0.15;
      // ripples and the thinking pulse fade between states, never pop (reduced motion: at once)
      listen = approach(listen, st === "listening", reduce ? 1 : 0.12);
      think = approach(think, st === "thinking", reduce ? 1 : 0.12);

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
      if (listen > 0) {
        const rings = reduce ? [0.5] : [0, 1 / 3, 2 / 3].map((o) => (t * 0.8 + o) % 1);
        for (const p of rings) {
          const r = L * (0.75 + p * 0.55);
          g.strokeStyle = `rgba(${hr},${hg},${hb},${(reduce ? 0.35 : (1 - p) * 0.45) * (0.4 + energy) * listen})`;
          g.lineWidth = Math.max(1, L * 0.02 * (1 + energy));
          g.beginPath();
          g.arc(c, c, r, 0, Math.PI * 2);
          g.stroke();
        }
      }

      // thinking: an arc turning round the face, faster with more tools in flight; a still ring with reduced motion
      if (think > 0) {
        const from = reduce ? 0 : (t * thinkingSpeed(nTools) * Math.PI * 2) % (Math.PI * 2);
        g.strokeStyle = `rgba(${hr},${hg},${hb},${0.85 * think})`;
        g.lineWidth = Math.max(1, L * 0.07);
        g.lineCap = "round";
        g.beginPath();
        g.arc(c, c, L * 1.15, from, from + (reduce ? Math.PI * 2 : Math.PI * 0.6));
        g.stroke();
      }

      // a lean in while working or speaking, and a small settle once it goes quiet (motion.ts)
      lean = approach(lean, !reduce && (nTools > 0 || st === "speaking"), 0.06);
      const settle = st === "idle" && !reduce ? settleSway((now - quietAt) / 1000) : 0;
      if (face.current) {
        face.current.style.transform = `rotate(${settle + lean / 4}rad) scale(${reduce ? 1 : 1 + Math.sin(t * 1.4) * 0.015 + energy * 0.12})`;
        face.current.style.filter = grey > 0.01 ? `grayscale(${grey.toFixed(2)})` : "";
      }

      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [size, level, speech]);

  const label = state === "thinking" && tools > 1 ? `${NAME} is thinking (${tools} tools running)` : `${NAME} is ${state}`;
  return (
    <span data-leaf className="relative grid shrink-0 place-items-center" style={{ width: size, height: size }} aria-label={label} role="img">
      <canvas ref={ref} className="absolute inset-0" style={{ width: size, height: size }} aria-hidden="true" />
      <span ref={face} className="relative grid place-items-center"><Avatar size={Math.round(size * 0.6)} /></span>
    </span>
  );
}

const MARK_RING = 2 * Math.PI * 10.9;

/** The app icon: the Tactwell mark on a deep tile lit from above, inside a thin ring with a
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
      </defs>
      <rect width="32" height="32" rx="7.2" fill={`url(#am-b${id})`} />
      <rect width="32" height="32" rx="7.2" fill={`url(#am-g${id})`} />
      <circle cx="16" cy="16" r="10.9" fill="none" stroke={T.glow} strokeOpacity=".16" strokeWidth=".55" />
      <circle cx="16" cy="16" r="10.9" fill="none" stroke={T.glow} strokeOpacity=".85" strokeWidth=".8" strokeLinecap="round"
        strokeDasharray={`${MARK_RING * Math.max(0.001, Math.min(1, arc))} ${MARK_RING}`} transform="rotate(-90 16 16)"
        className="transition-[stroke-dasharray] duration-200" />
      <g transform="translate(16 16) scale(.55) translate(-16 -16)"><TactwellMark size={32} label="" /></g>
    </svg>
  );
}

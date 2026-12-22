import { useEffect, useRef, type RefObject } from "react";
import { Core, type CoreState } from "../core/engine";
import { AREAS, ball, globe, inked, mind, portrait, withRing, type Area, type Ink } from "../core/shapes";
import { T } from "../tokens";
import Avatar from "./Avatar";

type RGB = [number, number, number];
const rgb = (hex: string): RGB => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as RGB;
const token = (name: string, or: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || or;

/** Letters as they stand on the page (or `text`, centered at `px` high), drawn off screen and read back as points. */
function letters(n: number, cx: number, cy: number, from: HTMLElement | { text: string; px: number }): Float32Array | null {
  const c = document.createElement("canvas"), k = 2;
  const g = c.getContext("2d", { willReadFrequently: true });
  if (!g) return null;
  const read = (left: number, top: number) => inked(n, g.getImageData(0, 0, c.width, c.height), left - cx, top - cy, 1 / k);
  if (!(from instanceof HTMLElement)) {
    const font = `300 ${from.px}px ${getComputedStyle(document.body).fontFamily}`;
    g.font = font;
    const w = g.measureText(from.text).width + 8;
    c.width = Math.ceil(w * k);
    c.height = Math.ceil(from.px * 1.3 * k);
    g.scale(k, k);
    g.font = font;
    g.textBaseline = "middle";
    g.fillText(from.text, 4, from.px * 0.65);
    return read(cx - w / 2, cy - from.px * 0.65);
  }
  const box = from.getBoundingClientRect();
  // off the screen (scrolled away, or another page is open): there's no clock to come from
  if (!box.width || box.bottom < 0 || box.top > innerHeight) return null;
  c.width = Math.ceil(box.width * k);
  c.height = Math.ceil(box.height * 1.3 * k);
  g.scale(k, k);
  const walk = document.createTreeWalker(from, NodeFilter.SHOW_TEXT), range = document.createRange();
  while (walk.nextNode()) {
    const node = walk.currentNode as Text, css = getComputedStyle(node.parentElement!);
    range.selectNodeContents(node);
    const at = range.getBoundingClientRect();
    g.font = `${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
    g.letterSpacing = css.letterSpacing === "normal" ? "0px" : css.letterSpacing;
    g.fillText(node.data, at.left - box.left, at.top - box.top + box.height * 0.15 + g.measureText(node.data).fontBoundingBoxAscent);
  }
  return read(box.left, box.top - box.height * 0.15);
}

/** The drawn avatar as pixels. A drawing in the page has to become an image first. */
async function pixels(el: Element): Promise<Ink> {
  const img = new Image(), side = 200;
  img.src = el instanceof HTMLImageElement ? el.src : `data:image/svg+xml,${encodeURIComponent(new XMLSerializer().serializeToString(el))}`;
  await img.decode();
  const c = document.createElement("canvas");
  c.width = c.height = side;
  const g = c.getContext("2d", { willReadFrequently: true })!;
  g.drawImage(img, 0, 0, side, side);
  return g.getImageData(0, 0, side, side);
}

/** The assistant's living core, over the whole layer: the resting clock's digits come loose, become the avatar the
 *  user picked, and settle back into the time afterwards. `leaving` starts the way home. `onFail` hands over to the
 *  drawn face. */
export default function MindCore({ state, areas, say, leaving, mic, speech, size, lift, onFail }: {
  state: CoreState; areas: Area[]; say: string; leaving: boolean; mic: RefObject<number>; speech: RefObject<number>;
  size: number; lift: number; onFail: () => void;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const now = useRef({ state, areas, say, leaving });
  now.current = { state, areas, say, leaving };
  const art = useRef<HTMLSpanElement | null>(null);
  const fail = useRef(onFail);
  fail.current = onFail;

  useEffect(() => {
    const box = ref.current;
    if (!box) return;
    // a canvas of its own each time: a freed one can't draw again
    const canvas = box.appendChild(document.createElement("canvas"));
    canvas.className = "h-full w-full";
    let core: Core;
    try { core = new Core(canvas, rgb(T.ink)); } catch (e) { console.warn("WebGL core:", e); fail.current(); return () => canvas.remove(); }
    const arc = rgb(token("--color-arc", T.sky)), text = rgb(T.text), warm = rgb(T.warm), glow = rgb(T.glow);
    const LOOK: Record<string, [RGB, RGB]> = {
      clock: [text, text], listening: [arc, text], thinking: [arc, warm], speaking: [glow, warm], say: [arc, text],
    };
    const n = core.count;
    let face: Ink | null = null; // the avatar, once it has been read
    const self = (half: number) => (face && portrait(n, face, half)) ?? ball(n, half * 0.8);
    let w = 0, h = 0, cy = 0, raf = 0, last = 0, start = 0, key = "";
    const measure = () => {
      w = canvas.clientWidth; h = canvas.clientHeight; cy = h / 2 - lift;
      core.size(w, h);
    };
    // shapes are made around the screen's middle; its own sit a little above it, over the words
    const raise = (p: Float32Array) => { for (let i = 1; i < p.length; i += 4) p[i] += cy - h / 2; return p; };
    const clock = () => {
      const el = document.querySelector<HTMLElement>("[data-clock]");
      return (el && letters(n, w / 2, h / 2, el)) ?? raise(ball(n, 5)); // no clock in sight: out of one point of light
    };
    const shape = (k: string): Float32Array => {
      if (k === "clock") return clock();
      if (k === "listening") return raise(globe(n, size * 1.2));
      if (k === "thinking") return raise(mind(n, size * 1.35, self(size * 0.4)));
      if (k.startsWith("say:")) {
        const word = k.slice(4), px = Math.min(size * 1.15, (size * 3.6) / word.length);
        const body = letters(n, w / 2, h / 2, { text: word, px });
        if (body) return raise(withRing(body, size));
      }
      return raise(withRing(self(size * 0.92), size));
    };
    const read = () => {
      const el = art.current?.querySelector("img,svg");
      if (el) pixels(el).then((p) => { face = p; if (key === "speaking" || key === "thinking") key = ""; }).catch(() => { /* the ball of light stays */ });
    };
    read();
    const swapped = new MutationObserver(read); // the picked face arrives a moment after its placeholder
    if (art.current) swapped.observe(art.current, { childList: true, subtree: true });
    measure();
    core.place(clock());
    const tint: RGB = [...text], hot: RGB = [...text];
    const draw = (ms: number) => {
      raf = requestAnimationFrame(draw);
      if (ms / 1000 - last < 1 / 75) return; // about 60 pictures a second is enough on a 120 Hz screen
      const t = ms / 1000, dt = last ? Math.min(t - last, 0.1) : 1 / 60;
      last = t;
      start ||= t;
      const s = now.current;
      // the first beat holds the clock itself, so the eye sees that it's the clock that wakes
      const want = s.leaving || t - start < 0.12 ? "clock" : s.state === "speaking" && s.say ? `say:${s.say}`
        : s.state === "idle" || s.state === "offline" ? "speaking" : s.state;
      if (want !== key) { key = want; core.gather(shape(key)); }
      const flat = key === "clock" || key.startsWith("say:");
      const [a, b] = LOOK[key.split(":")[0]];
      for (let i = 0; i < 3; i++) { tint[i] += (a[i] - tint[i]) * Math.min(1, dt * 4); hot[i] += (b[i] - hot[i]) * Math.min(1, dt * 4); }
      core.frame(t, dt, {
        live: {
          mic: key === "listening" ? mic.current ?? 0 : 0,
          // a browser voice has no level to read: it gets a speaking cadence instead (as the drawn face does)
          voice: s.state === "speaking" && !s.leaving ? Math.max(speech.current ?? 0, 0.16 + 0.12 * Math.sin(t * 6.1) * Math.sin(t * 2.3)) : 0,
          lit: AREAS.map((x) => (key === "thinking" && s.areas.includes(x) ? 1 : 0)),
        },
        look: { tint, hot }, radius: size, turn: flat ? "flat" : key === "speaking" ? "sway" : "round", tight: flat ? 95 : 42, stir: flat ? 0.6 : 7,
      });
    };
    raf = requestAnimationFrame(draw);
    const resized = new ResizeObserver(() => { if (canvas.clientWidth !== w || canvas.clientHeight !== h) { measure(); key = ""; } });
    resized.observe(canvas);
    const lost = (e: Event) => { e.preventDefault(); fail.current(); };
    canvas.addEventListener("webglcontextlost", lost);
    return () => {
      cancelAnimationFrame(raf);
      resized.disconnect();
      swapped.disconnect();
      canvas.removeEventListener("webglcontextlost", lost);
      core.free();
      canvas.remove();
    };
  }, [mic, speech, size, lift]);

  return (
    <div ref={ref} className="absolute inset-0" aria-hidden="true">
      <span ref={art} hidden><Avatar size={200} /></span>
    </div>
  );
}

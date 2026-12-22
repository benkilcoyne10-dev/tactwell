/** What the assistant's particles gather into (DESIGN.md "The living core"). Every point is x, y, z in CSS pixels from the
 *  middle of the screen, plus a tag: 0..1 is how bright it is, 2 + n puts it in part n of its mind. Points are drawn
 *  independently at random, so any first part of a shape is still the whole shape and a slow screen can draw fewer. */

/** The parts of its mind that light up while it works, each with what it's doing in plain words. */
export const AREAS = ["calendar", "mail", "house", "body", "memory", "music", "tasks", "world"] as const;
export type Area = (typeof AREAS)[number];

const WORK: Record<Area, string> = {
  calendar: "Looking at your calendar", mail: "Reading your mail", house: "Working on the house",
  body: "Checking how you're doing", memory: "Remembering", music: "Setting the music",
  tasks: "Going through your list", world: "Looking it up",
};
const NAMES: [Area, RegExp][] = [
  ["calendar", /calendar|event|schedule|shift|free_time|week|remind|timer|alarm/],
  ["mail", /mail|inbox|draft|message|text_|sms|call/],
  ["music", /spotify|music|song|play|volume|speaker|surround|bluetooth/],
  ["house", /light|house|lock|garage|thermostat|scene|protocol|camera|plug|switch|sensor|device/],
  ["body", /garmin|sleep|health|workout|lift|gym|habit|protein|training/],
  ["memory", /remember|recall|memory|note|mindmap|conversation|archive|journal|person|glossary|log/],
  ["tasks", /task|loop|mission|plan|project|chain|assign|staff|goal|file/],
];

/** Which part of it a tool belongs to; anything unknown is the outside world. */
export function areaOf(tool: string): Area {
  const t = tool.toLowerCase();
  return NAMES.find(([, re]) => re.test(t))?.[0] ?? "world";
}

type ToolEvent = { topic: string; ts?: number; data?: Record<string, unknown> };

/** The parts at work right now, newest first: tools called and not finished. `events` come newest first. */
export function areasInFlight(events: ToolEvent[], nowS: number, windowS = 120): Area[] {
  const ended = new Set<string>();
  const out: Area[] = [];
  for (const ev of events) {
    if (nowS - (ev.ts ?? 0) > windowS) break;
    const id = String(ev.data?.id ?? "");
    if (ev.topic === "brain.tool_end") ended.add(id);
    else if (ev.topic === "brain.tool_call" && !ended.has(id)) {
      const area = areaOf(String(ev.data?.name ?? ""));
      if (!out.includes(area)) out.push(area);
    }
  }
  return out;
}

export const workLine = (areas: Area[]): string => (areas.length ? WORK[areas[0]] : "");

/** The one figure an answer is about, short enough to stand in the middle of the room: a price, a time, a
 *  temperature, a share or a length of time. None when the sentence has no figure, or several that compete. */
export function headline(caption: string): string {
  const s = caption.replace(/\s+/g, " ");
  const found: string[] = [];
  const rest = s
    .replace(/\$\d[\d,]*(?:\.\d\d)?/g, (m) => (found.push(m), " "))
    .replace(/\b(\d{1,2}:\d\d)(?:\s?[ap]\.?m\b\.?)?/gi, (_, t: string) => (found.push(t), " "))
    .replace(/\b(\d{1,2})\s?([ap])\.?m\b\.?/gi, (_, h: string, x: string) => (found.push(`${h} ${x.toUpperCase()}M`), " "))
    .replace(/(-?\d{1,3})\s?(?:°\s?[FC]?|degrees\b)/gi, (_, n: string) => (found.push(`${n}°`), " "))
    .replace(/\b(\d{1,3}(?:\.\d)?)\s?(?:%|percent\b)/gi, (_, n: string) => (found.push(`${n}%`), " "));
  rest.replace(/\b(\d{1,3})\s(min|hour|day|week|mile)(?:ute)?s?\b/gi, (_, n: string, u: string) => (found.push(`${n} ${u.toLowerCase()}${n === "1" || /min/i.test(u) ? "" : "s"}`), " "));
  return found.length === 1 && found[0].length <= 8 ? found[0] : "";
}

const TAU = Math.PI * 2;
const GOLDEN = Math.PI * (3 - Math.sqrt(5));

/** A small seeded generator (mulberry32): the same shape every time, and tests can rely on it. */
export function seeded(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

type Put = (i: number, r: () => number) => [number, number, number, number];
function fill(n: number, seed: number, put: Put): Float32Array {
  const out = new Float32Array(n * 4), r = seeded(seed);
  for (let i = 0; i < n; i++) out.set(put(i, r), i * 4);
  return out;
}

/** A soft ball of light: what stands in while the chosen face is still being read. */
export function ball(n: number, size: number): Float32Array {
  return fill(n, 11, (_, r) => {
    const y = 2 * r() - 1, a = r() * TAU, w = Math.sqrt(1 - y * y), k = size * r() ** 0.5;
    return [Math.cos(a) * w * k, y * k, Math.sin(a) * w * k, 0.3 + r() * 0.3];
  });
}

/** The assistant itself: the face the user picked (its drawing, read back as pixels), cupped like a shallow bowl, with
 *  its edges brightest. A face drawn on a round badge keeps only a dusting of the badge, so the figure reads. `size` is
 *  half its height. Null when there's nothing drawn. */
export function portrait(n: number, ink: Ink, size: number): Float32Array | null {
  const { data, width: w, height: h } = ink, at = (x: number, y: number) => (y * w + x) * 4;
  const solid = (i: number) => data[i + 3] > 110;
  let count = 0;
  for (let i = 0; i < data.length; i += 4) if (solid(i)) count++;
  if (!count) return null;
  // most of the square covered: a badge, whose own colour is the one just inside its top edge
  const top = at(w >> 1, Math.round(h * 0.05)), badge = count > w * h * 0.6 && solid(top);
  const figure = (x: number, y: number) => {
    if (x < 0 || y < 0 || x >= w || y >= h) return false;
    const i = at(x, y);
    return solid(i) && !(badge && Math.abs(data[i] - data[top]) + Math.abs(data[i + 1] - data[top + 1]) + Math.abs(data[i + 2] - data[top + 2]) < 60);
  };
  const spots: number[] = [], upTo: number[] = [], bright: number[] = [];
  let sum = 0;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const on = figure(x, y);
    if (!on && !solid(at(x, y))) continue;
    const edge = on && !(figure(x - 1, y) && figure(x + 1, y) && figure(x, y - 1) && figure(x, y + 1));
    sum += edge ? 4 : on ? 1 : 0.05;
    spots.push(y * w + x); upTo.push(sum); bright.push(edge ? 0.85 : on ? 0.4 : 0.14);
  }
  return fill(n, 11, (_, r) => {
    const want = r() * sum;
    let lo = 0, hi = spots.length - 1;
    while (lo < hi) { const m = (lo + hi) >> 1; if (upTo[m] < want) lo = m + 1; else hi = m; }
    const x = (((spots[lo] % w) + r()) / w) * 2 - 1, y = ((Math.floor(spots[lo] / w) + r()) / h) * 2 - 1;
    return [x * size, y * size, ((x * x + y * y) * 0.32 - 0.16 + (r() - 0.5) * 0.05) * size, bright[lo] + r() * 0.15];
  });
}

/** Listening: a hollow globe around the words, open to every side. */
export function globe(n: number, radius: number): Float32Array {
  return fill(n, 23, (i, r) => {
    const band = r() < 0.3; // three meridian rings give the globe its lines
    const y = band ? 2 * r() - 1 : 1 - (2 * (i % 4096) + 1) / 4096;
    const a = band ? Math.floor(r() * 6) * (TAU / 6) : (i % 4096) * GOLDEN;
    const w = Math.sqrt(Math.max(0, 1 - y * y));
    const k = radius * (band ? 1.02 : 0.985 + r() * 0.03);
    return [Math.cos(a) * w * k, y * k, Math.sin(a) * w * k, band ? 0.95 : 0.35 + r() * 0.3];
  });
}

/** Where a part of its mind sits, on a loose shell. */
export function areaAt(k: number, radius: number): [number, number, number] {
  const y = 1 - (2 * k + 1) / AREAS.length, w = Math.sqrt(1 - y * y), a = k * GOLDEN + 0.4;
  return [Math.cos(a) * w * radius, y * radius * 0.86, Math.sin(a) * w * radius];
}

/** Thinking: the parts of its mind as clouds of light with threads between them, and itself (`self`, small) in the middle. */
export function mind(n: number, radius: number, self: Float32Array): Float32Array {
  const K = AREAS.length;
  return fill(n, 37, (i, r) => {
    if (r() < 0.2) return [self[i * 4], self[i * 4 + 1], self[i * 4 + 2], self[i * 4 + 3] * 0.8];
    const k = Math.floor(r() * K), [cx, cy, cz] = areaAt(k, radius * 0.84);
    if (r() < 0.34) { // a thread to another part, or to the middle
      const to = r() < 0.4 ? null : areaAt((k + 1 + Math.floor(r() * 3)) % K, radius * 0.84), t = r();
      const bow = Math.sin(t * Math.PI) * radius * 0.12;
      return [cx + ((to?.[0] ?? 0) - cx) * t, cy + ((to?.[1] ?? 0) - cy) * t - bow, cz + ((to?.[2] ?? 0) - cz) * t,
        0.16 + 0.2 * r()];
    }
    const a = r() * TAU, y = 2 * r() - 1, w = Math.sqrt(1 - y * y), d = radius * 0.2 * r() ** 1.6;
    return [cx + Math.cos(a) * w * d, cy + y * d, cz + Math.sin(a) * w * d, 2 + k];
  });
}

/** Its voice as a ring around `body`: a third of the points leave it for the ring, which rides the sound (engine.ts). */
export function withRing(body: Float32Array, size: number): Float32Array {
  const r = seeded(41);
  for (let i = 0; i < body.length; i += 4) {
    if (r() > 0.34) continue;
    const a = r() * TAU, k = size * (1.42 + (r() - 0.5) * 0.02 + (r() < 0.25 ? 0.12 : 0));
    body.set([Math.cos(a) * k, Math.sin(a) * k, (r() - 0.5) * size * 0.1, 0.8], i);
  }
  return body;
}

export type Ink = { data: Uint8ClampedArray; width: number; height: number };

/** Points spread evenly over drawn letters. `left` and `top` place the drawing, `scale` is CSS pixels per drawn one. */
export function inked(n: number, ink: Ink, left: number, top: number, scale: number): Float32Array | null {
  const on: number[] = [];
  for (let p = 0, i = 3; i < ink.data.length; p++, i += 4) if (ink.data[i] > 110) on.push(p);
  if (!on.length) return null;
  return fill(n, 53, (_, r) => {
    const p = on[Math.floor(r() * on.length)];
    return [left + ((p % ink.width) + r()) * scale, top + (Math.floor(p / ink.width) + r()) * scale, (r() - 0.5) * 3,
      0.42 + r() * 0.26];
  });
}

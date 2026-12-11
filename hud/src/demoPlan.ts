// The sample floor plan for the synthetic demo: a made-up small house. It is not modeled on any real
// house. Nothing here reads devices, rooms, photos or the layout API, and the real renderer (Floorplan.tsx,
// HomeMap.tsx) never reads this. tests/tactwell.test.ts holds it to these rules (checkPlan below):
//   Living | Hall | Bedroom stay side by side and readable; every room opens off the hall or the living room;
//   Living and Bedroom share no wall and no doorway; each door swings into its own room; the outside walls are
//   closed except windows and one front door into the hall; every room is reachable from the front door.

export type Pt = { x: number; y: number };
export type Seg = { a: Pt; b: Pt };
export type Room = { id: string; label: string; x: number; y: number; w: number; h: number; labelAt?: Pt; small?: boolean };
/** A doorway between two rooms (or a room and OUTSIDE). A door has a hinge, an open leaf and the room it swings
 *  into; an opening ("open") is a cased gap with nothing to swing. */
export type Opening = { id: string; from: string; to: string; gap: Seg; kind: "door" | "open"; hinge?: Pt; leaf?: Pt; swing?: string };
export type Plan = { width: number; height: number; rooms: Room[]; openings: Opening[]; windows: Seg[] };
export type Shape =
  | { kind: "wall"; seg: Seg }
  | { kind: "window"; seg: Seg }
  | { kind: "door-leaf"; seg: Seg; door?: string }
  | { kind: "door-arc"; from: Pt; to: Pt; r: number; sweep: 0 | 1; center: Pt; door?: string }
  | { kind: "label"; at: Pt; text: string; small: boolean };

export const OUTSIDE = "outside";
const p = (x: number, y: number): Pt => ({ x, y });
const s = (x1: number, y1: number, x2: number, y2: number): Seg => ({ a: p(x1, y1), b: p(x2, y2) });

// 400 x 300. Left: Living over Kitchen. Middle: the Hall, front door at its foot. Right: Bedroom, Bath, Bedroom 2.
const W = 400, H = 300, HX = 160, BX = 230;

export const DEMO_PLAN: Plan = {
  width: W,
  height: H,
  rooms: [
    { id: "living", label: "Living", x: 0, y: 0, w: HX, h: 170, labelAt: p(80, 80) },
    { id: "kitchen", label: "Kitchen", x: 0, y: 170, w: HX, h: H - 170, labelAt: p(80, 240) },
    { id: "hall", label: "Hall", x: HX, y: 0, w: BX - HX, h: H },
    { id: "bedroom", label: "Bedroom", x: BX, y: 0, w: W - BX, h: 125, labelAt: p(325, 58) },
    { id: "bath", label: "Bath", x: BX, y: 125, w: W - BX, h: 65, labelAt: p(325, 158), small: true },
    { id: "bedroom2", label: "Bedroom 2", x: BX, y: 190, w: W - BX, h: H - 190, labelAt: p(325, 248) },
  ],
  openings: [
    { id: "living-door", from: "living", to: "hall", kind: "door", gap: s(HX, 110, HX, 140), hinge: p(HX, 140), leaf: p(HX - 30, 140), swing: "living" },
    { id: "kitchen-opening", from: "living", to: "kitchen", kind: "open", gap: s(40, 170, 120, 170) },
    { id: "bedroom-door", from: "bedroom", to: "hall", kind: "door", gap: s(BX, 80, BX, 110), hinge: p(BX, 110), leaf: p(BX + 30, 110), swing: "bedroom" },
    { id: "bath-door", from: "bath", to: "hall", kind: "door", gap: s(BX, 140, BX, 170), hinge: p(BX, 170), leaf: p(BX + 30, 170), swing: "bath" },
    { id: "bedroom2-door", from: "bedroom2", to: "hall", kind: "door", gap: s(BX, 220, BX, 250), hinge: p(BX, 250), leaf: p(BX + 30, 250), swing: "bedroom2" },
    { id: "front-door", from: "hall", to: OUTSIDE, kind: "door", gap: s(180, H, 210, H), hinge: p(210, H), leaf: p(210, H - 30), swing: "hall" },
  ],
  windows: [s(40, 0, 110, 0), s(280, 0, 350, 0), s(0, 215, 0, 265), s(W, 145, W, 170), s(W, 225, W, 275)],
};

// ---- axis-aligned segment arithmetic

const horizontal = (g: Seg) => g.a.y === g.b.y;
const lineKey = (g: Seg) => (horizontal(g) ? `h${g.a.y}` : `v${g.a.x}`);
const span = (g: Seg): [number, number] => (horizontal(g) ? [Math.min(g.a.x, g.b.x), Math.max(g.a.x, g.b.x)] : [Math.min(g.a.y, g.b.y), Math.max(g.a.y, g.b.y)]);
export const len = (g: Seg) => Math.hypot(g.b.x - g.a.x, g.b.y - g.a.y);
const fromSpan = (key: string, [a, b]: [number, number]): Seg => {
  const c = Number(key.slice(1));
  return key[0] === "h" ? s(a, c, b, c) : s(c, a, c, b);
};
/** Length two collinear segments share (0 if they aren't on one line). */
export function overlap(g: Seg, h: Seg): number {
  if (lineKey(g) !== lineKey(h) || horizontal(g) !== horizontal(h)) return 0;
  const [a0, a1] = span(g), [b0, b1] = span(h);
  return Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));
}
const covered = (g: Seg, by: Seg[]) => by.reduce((n, h) => n + overlap(g, h), 0);
export const edges = (r: Room) => ({
  top: s(r.x, r.y, r.x + r.w, r.y), bottom: s(r.x, r.y + r.h, r.x + r.w, r.y + r.h),
  left: s(r.x, r.y, r.x, r.y + r.h), right: s(r.x + r.w, r.y, r.x + r.w, r.y + r.h),
});

/** The walls: every room edge, merged where rooms share one, less the doorways and windows. */
export function wallsOf(plan: Plan): Seg[] {
  const lines = new Map<string, [number, number][]>();
  for (const r of plan.rooms) for (const e of Object.values(edges(r))) {
    const k = lineKey(e);
    lines.set(k, [...(lines.get(k) ?? []), span(e)]);
  }
  const gaps = [...plan.openings.map((o) => o.gap), ...plan.windows];
  const out: Seg[] = [];
  for (const [k, list] of lines) {
    const merged: [number, number][] = [];
    for (const [a, b] of list.sort((x, y) => x[0] - y[0])) {
      const last = merged[merged.length - 1];
      if (last && a <= last[1]) last[1] = Math.max(last[1], b);
      else merged.push([a, b]);
    }
    let pieces = merged;
    for (const g of gaps.filter((g) => lineKey(g) === k)) {
      const [g0, g1] = span(g);
      pieces = pieces.flatMap(([a, b]) => (g1 <= a || g0 >= b ? [[a, b] as [number, number]]
        : ([[a, g0], [g1, b]] as [number, number][]).filter(([x, y]) => y > x)));
    }
    out.push(...pieces.map((sp) => fromSpan(k, sp)));
  }
  return out;
}

/** What to draw: walls, windows, each door's leaf and swing (inside its own room), and the room names. */
export function planShapes(plan: Plan = DEMO_PLAN): Shape[] {
  const out: Shape[] = wallsOf(plan).map((seg) => ({ kind: "wall", seg }));
  for (const seg of plan.windows) out.push({ kind: "window", seg });
  for (const o of plan.openings) {
    if (o.kind !== "door" || !o.hinge || !o.leaf) continue;
    const far = o.gap.a.x === o.hinge.x && o.gap.a.y === o.hinge.y ? o.gap.b : o.gap.a; // the gap's free end
    const r = Math.hypot(far.x - o.hinge.x, far.y - o.hinge.y);
    out.push({ kind: "door-leaf", seg: { a: o.hinge, b: o.leaf }, door: o.id });
    // SVG sweep 1 turns clockwise on screen (y grows downward): the sign of the cross product picks it
    const cross = (far.x - o.hinge.x) * (o.leaf.y - o.hinge.y) - (far.y - o.hinge.y) * (o.leaf.x - o.hinge.x);
    out.push({ kind: "door-arc", from: far, to: o.leaf, r, center: o.hinge, sweep: cross > 0 ? 1 : 0, door: o.id });
  }
  for (const r of plan.rooms) out.push({ kind: "label", at: r.labelAt ?? p(r.x + r.w / 2, r.y + r.h / 2), text: r.label, small: !!r.small });
  return out;
}

export const arcPath = (a: Extract<Shape, { kind: "door-arc" }>) => `M${a.from.x} ${a.from.y}A${a.r} ${a.r} 0 0 ${a.sweep} ${a.to.x} ${a.to.y}`;

const inside = (q: Pt, r: Room) => q.x >= r.x && q.x <= r.x + r.w && q.y >= r.y && q.y <= r.y + r.h;
const area = (a: Room, b: Room) =>
  Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
const touch = (a: Room, b: Room) => {
  const ea = Object.values(edges(a)), eb = Object.values(edges(b));
  return ea.reduce((n, g) => n + eb.reduce((m, h) => m + overlap(g, h), 0), 0);
};

/** Every rule the drawing breaks; empty means it reads as the small house it's meant to be. */
export function checkPlan(plan: Plan = DEMO_PLAN, shapes: Shape[] = planShapes(plan)): string[] {
  const bad: string[] = [];
  const room = (id: string) => plan.rooms.find((r) => r.id === id);
  for (const want of ["Living", "Hall", "Bedroom", "Kitchen", "Bath", "Bedroom 2"])
    if (!plan.rooms.some((r) => r.label === want)) bad.push(`no ${want}`);
  const L = room("living"), Hl = room("hall"), B = room("bedroom");
  if (!L || !Hl || !B) return [...bad, "Living, Hall or Bedroom is missing"];
  // the three the handoff named, still side by side and readable
  if (!(L.x + L.w === Hl.x && Hl.x + Hl.w === B.x && L.y === Hl.y && B.y === Hl.y)) bad.push("Living | Hall | Bedroom aren't side by side");
  if (touch(L, B) > 0) bad.push("Living and Bedroom share a wall");
  // rooms tile the house: inside it, never overlapping, nothing left over
  let total = 0;
  plan.rooms.forEach((r, i) => {
    total += r.w * r.h;
    if (r.x < 0 || r.y < 0 || r.x + r.w > plan.width || r.y + r.h > plan.height) bad.push(`${r.label} sticks out of the house`);
    plan.rooms.slice(i + 1).forEach((q) => { if (area(r, q) > 0) bad.push(`${r.label} overlaps ${q.label}`); });
  });
  if (total !== plan.width * plan.height) bad.push("the rooms don't fill the house");
  const walls = shapes.filter((x): x is Extract<Shape, { kind: "wall" }> => x.kind === "wall").map((x) => x.seg);
  // every doorway sits on a wall its two rooms share (or the outside wall), and is left open
  const outline = [s(0, 0, plan.width, 0), s(0, plan.height, plan.width, plan.height), s(0, 0, 0, plan.height), s(plan.width, 0, plan.width, plan.height)];
  const onEdge = (g: Seg, r: Room) => Object.values(edges(r)).some((e) => overlap(e, g) === len(g));
  for (const o of plan.openings) {
    const a = room(o.from), b = o.to === OUTSIDE ? null : room(o.to);
    if (!a || (o.to !== OUTSIDE && !b)) { bad.push(`${o.id} joins a room that isn't there`); continue; }
    if (!onEdge(o.gap, a) || (b ? !onEdge(o.gap, b) : !outline.some((e) => overlap(e, o.gap) === len(o.gap)))) bad.push(`${o.id} isn't on a wall its rooms share`);
    if (covered(o.gap, walls) > 0) bad.push(`${o.id} is walled over`);
    const pair = [o.from, o.to].sort().join("+");
    if (pair === "bedroom+living") bad.push("a doorway joins Living and Bedroom");
  }
  // the bedrooms and the bath are reached by the hall, as a house's are
  for (const id of ["living", "bedroom", "bath", "bedroom2"])
    if (!plan.openings.some((o) => o.kind === "door" && [o.from, o.to].includes(id) && [o.from, o.to].includes("hall"))) bad.push(`${room(id)?.label ?? id} has no door to the hall`);
  // one way in from outside, into the hall
  const front = plan.openings.filter((o) => o.to === OUTSIDE || o.from === OUTSIDE);
  if (front.length !== 1 || ![front[0].from, front[0].to].includes("hall")) bad.push("not exactly one front door, into the hall");
  // every room reachable from the front door
  const seen = new Set<string>([OUTSIDE]);
  for (let grew = true; grew;) {
    grew = false;
    for (const o of plan.openings) for (const [x, y] of [[o.from, o.to], [o.to, o.from]])
      if (seen.has(x) && !seen.has(y)) { seen.add(y); grew = true; }
  }
  for (const r of plan.rooms) if (!seen.has(r.id)) bad.push(`${r.label} can't be reached from the front door`);
  // the outside walls are closed except windows and the front door
  const windows = plan.windows;
  for (const w of windows) if (!outline.some((e) => overlap(e, w) === len(w))) bad.push("a window isn't on an outside wall");
  const perimeter = 2 * (plan.width + plan.height);
  const shut = outline.reduce((n, e) => n + covered(e, walls) + covered(e, windows) + covered(e, front.map((o) => o.gap)), 0);
  if (shut !== perimeter) bad.push("a gap in the outside walls");
  // inside walls: each wall two rooms share is closed except its doorways
  plan.rooms.forEach((r, i) => plan.rooms.slice(i + 1).forEach((q) => {
    for (const e of Object.values(edges(r))) for (const f of Object.values(edges(q))) {
      const shared = overlap(e, f);
      if (!shared) continue;
      const doorway = plan.openings.filter((o) => [o.from, o.to].includes(r.id) && [o.from, o.to].includes(q.id)).reduce((n, o) => n + overlap(e, o.gap), 0);
      if (covered(e, walls.filter((w) => overlap(w, f) > 0)) < shared - doorway) bad.push(`a gap between ${r.label} and ${q.label} that isn't a doorway`);
    }
  }));
  // each door swings into its own room, and there are no thresholds
  const arcs = shapes.filter((x): x is Extract<Shape, { kind: "door-arc" }> => x.kind === "door-arc");
  const doors = plan.openings.filter((o) => o.kind === "door");
  if (arcs.length !== doors.length) bad.push("not one swing arc per door");
  for (const o of doors) {
    const into = o.swing ? room(o.swing) : undefined;
    const arc = arcs.find((a) => o.hinge && a.center.x === o.hinge.x && a.center.y === o.hinge.y);
    if (!into || !arc || !o.leaf || ![o.from, o.to].includes(into.id)) { bad.push(`${o.id} has no swing into one of its rooms`); continue; }
    const mid = { x: arc.center.x + ((arc.from.x + arc.to.x) / 2 - arc.center.x) * Math.SQRT2, y: arc.center.y + ((arc.from.y + arc.to.y) / 2 - arc.center.y) * Math.SQRT2 };
    if (![arc.from, arc.to, mid, o.leaf].every((q) => inside(q, into))) bad.push(`${o.id} swings out of ${into.label}`);
    if (into.id === "hall" && o.to !== OUTSIDE && o.from !== OUTSIDE) bad.push(`${o.id} swings out into the hall`); // only the front door opens inward to the hall
  }
  for (const sh of shapes) if ((sh.kind as string) === "threshold") bad.push("a threshold is drawn");
  return bad;
}

// ---- the live demo: made-up lights, doors and motion for the sample house, so a new user sees what the app
// does before any device is connected. Pure: no clock, no API, no devices. Room and door ids are DEMO_PLAN's.

export type DemoState = { lights: string[]; open: string[]; motion: string | null; at: string; say: string };
type Beat = { at: string; say: string; on?: string[]; off?: string[]; open?: string[]; shut?: string[]; motion: string | null };

/** A made-up evening, one beat at a time; play loops it. */
export const STORY: Beat[] = [
  { at: "6:40 PM", say: "Front door opened", open: ["front-door"], motion: "hall" },
  { at: "6:40 PM", say: "Hall light on", on: ["hall"], shut: ["front-door"], motion: "hall" },
  { at: "6:42 PM", say: "Kitchen light on, hall off", on: ["kitchen"], off: ["hall"], motion: "kitchen" },
  { at: "7:15 PM", say: "Living light on", on: ["living"], motion: "living" },
  { at: "7:45 PM", say: "Kitchen empty: light off", off: ["kitchen"], motion: "living" },
  { at: "10:30 PM", say: "Bedtime: living off, bedroom on", on: ["hall", "bedroom"], off: ["living"], open: ["bedroom-door"], motion: "hall" },
  { at: "10:40 PM", say: "Bath light on", open: ["bath-door"], on: ["bath"], off: ["hall"], motion: "bath" },
  { at: "11:00 PM", say: "Good night: all off", off: ["bath", "bedroom"], shut: ["bath-door", "bedroom-door"], motion: null },
];

export const demoStart = (): DemoState =>
  ({ lights: [], open: ["living-door", "bedroom2-door"], motion: null, at: "6:30 PM", say: "Nobody home, every light off" });

const add = (list: string[], more: string[] = []) => [...new Set([...list, ...more])];
const drop = (list: string[], less: string[] = []) => list.filter((x) => !less.includes(x));

/** The state after story beat i (looping), applied to s. */
export function playBeat(s: DemoState, i: number): DemoState {
  const b = STORY[((i % STORY.length) + STORY.length) % STORY.length];
  return { lights: drop(add(s.lights, b.on), b.off), open: drop(add(s.open, b.open), b.shut), motion: b.motion, at: b.at, say: b.say };
}

const label = (id: string, plan: Plan) => plan.rooms.find((r) => r.id === id)?.label ?? id;

/** A tap on a room: its light flips. */
export function toggleLight(s: DemoState, room: string, plan: Plan = DEMO_PLAN): DemoState {
  const on = !s.lights.includes(room);
  return { ...s, lights: on ? add(s.lights, [room]) : drop(s.lights, [room]), at: "Now", say: `You turned the ${label(room, plan)} light ${on ? "on" : "off"}` };
}

/** A tap on a door: it opens or closes. */
export function toggleDoor(s: DemoState, door: string, plan: Plan = DEMO_PLAN): DemoState {
  const o = plan.openings.find((x) => x.id === door && x.kind === "door");
  if (!o) return s;
  const open = !s.open.includes(door);
  const name = door === "front-door" ? "Front door" : `${label(o.from, plan)} door`;
  return { ...s, open: open ? add(s.open, [door]) : drop(s.open, [door]), at: "Now", say: `${name} ${open ? "opened" : "closed"}` };
}

/** The plan's shapes with each door drawn as it stands: open doors keep their leaf and swing, a closed door's
 *  leaf lies across its doorway and has no swing. */
export function liveShapes(open: string[], plan: Plan = DEMO_PLAN): Shape[] {
  const shapes = planShapes(plan);
  const far = new Map(shapes.flatMap((x) => (x.kind === "door-arc" && x.door ? [[x.door, x.from] as const] : [])));
  return shapes.flatMap((x): Shape[] => {
    if (x.kind === "door-arc") return x.door && !open.includes(x.door) ? [] : [x];
    if (x.kind === "door-leaf" && x.door && !open.includes(x.door)) return [{ ...x, seg: { a: x.seg.a, b: far.get(x.door) ?? x.seg.b } }];
    return [x];
  });
}

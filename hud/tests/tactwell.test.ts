import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { T } from "../src/tokens.ts";
import { contrast } from "../src/a11y.ts";
import { CHAT_LABEL, CHAT_PLACEHOLDER, CHAT_TAGLINE, PUBLIC_NAME } from "../src/brand.ts";
import { DEMO_PLAN, STORY, arcPath, checkPlan, demoStart, liveShapes, planShapes, playBeat, toggleDoor, toggleLight, type Plan, type Shape } from "../src/demoPlan.ts";

// The Tactwell restyle of Today: exact palette, contrast, the naming boundary, the mark,
// and the sample floor plan's geometry.
const SRC = join(import.meta.dirname, "..", "src");
const read = (f: string) => readFileSync(join(SRC, f), "utf8");
const CSS = read("index.css");
const css = (name: string) => CSS.match(new RegExp(`--color-${name}:\\s*(#[0-9a-fA-F]{6})`))?.[1].toLowerCase();

const HANDOFF = {
  ink: "#101d1b",      // deep pine canvas
  chat: "#152522",     // pine chat
  panel: "#191e27",    // granite slate panels
  raised: "#222936",   // raised slate cards
  selected: "#3d557f", // slate-cobalt selected surfaces
  glow: "#7e9fd9",     // cobalt focus and active accents
  text: "#eef1f2",     // ivory text
  dim: "#a8b2b8",      // muted text
  amber: "#d7a769",    // sparse amber, the ring accent
} as const;

test("tactwell: the handoff's colors exactly, in index.css and tokens.ts", () => {
  for (const [name, hex] of Object.entries(HANDOFF)) {
    assert.equal(css(name), hex, `--color-${name}`);
    assert.equal(T[name as keyof typeof T], hex, `T.${name}`);
  }
});

const SURFACES = ["ink", "chat", "panel", "raised"] as const;

test("tactwell: ivory, muted and quiet text read at AA (4.5:1) on canvas, chat, panels and cards", () => {
  for (const fg of ["text", "dim", "faint"] as const)
    for (const bg of SURFACES) assert.ok(contrast(T[fg], T[bg]) >= 4.5, `${fg} on ${bg} is ${contrast(T[fg], T[bg]).toFixed(2)}:1`);
  assert.ok(contrast(T.text, T.selected) >= 4.5, "ivory on the selected fill");
});

test("tactwell: cobalt focus is 3:1 on every surface but the selected fill, where focus turns ivory", () => {
  for (const bg of SURFACES) assert.ok(contrast(T.glow, T[bg]) >= 3, `cobalt on ${bg}`);
  assert.ok(contrast(T.glow, T.selected) < 3); // 2.8:1, so the stylesheet swaps it
  assert.match(CSS, /\.bg-selected:focus-visible,\s*\[aria-current="page"\]:focus-visible\s*\{\s*outline-color:\s*var\(--color-text\)/);
  assert.ok(contrast(T.text, T.selected) >= 3);
  // the open page in the sidebar is the selected fill with ivory text (muted on it would be 3.5:1)
  assert.match(read("App.tsx"), /aria-current=\{tab === t\.key \? "page" : undefined\}[\s\S]{0,200}"bg-selected text-text"/);
});

test("tactwell: nothing quiet sits on the selected fill (faint would be 2.6:1, muted 3.5:1)", () => {
  assert.ok(contrast(T.faint, T.selected) < 4.5 && contrast(T.dim, T.selected) < 4.5);
  // the one card that put quiet text on it: the chosen count's label turns ivory
  assert.match(read("components/MindCard.tsx"), /shown === c\.key \? "text-text" : "text-faint"/);
  assert.match(CSS, /\.seg > button\[data-active="true"\] \{ @apply bg-selected text-text;/);
});

test("tactwell: the ring's amber and the mark's sage stand out from the canvas and panels (3:1, non-text)", () => {
  for (const c of [T.amber, T.sage]) for (const bg of SURFACES) assert.ok(contrast(c, T[bg]) >= 3, `${c} on ${bg}`);
});

test("tactwell: one public name, for the app, the assistant and the wake phrase", () => {
  assert.equal(PUBLIC_NAME, "Tactwell");
  assert.equal(CHAT_LABEL, "Assistant");
  assert.equal(CHAT_TAGLINE, "Your supportive co-pilot");
  assert.equal(CHAT_PLACEHOLDER, "Message Assistant");
  const app = read("App.tsx"), chat = read("components/Console.tsx");
  assert.match(app, /\{PUBLIC_NAME\}/);
  assert.doesNotMatch(app, />Basil</);
  assert.match(chat, /<div className="title truncate">\{CHAT_LABEL\}<\/div>/);
  assert.doesNotMatch(chat, /"Message Basil"/);
  for (const s of ["Listening for “${NAME}”", "Say “Hey ${NAME}”"]) assert.ok(chat.includes(s), s);
  assert.doesNotMatch(chat, /Hey Basil[”"]\)|“Basil”/);
  assert.match(app, /\{ key: "Basil", label: CHAT_LABEL,/); // the route key is unchanged; only its label is public
  assert.equal(read("brand.ts").match(/"Tactwell"/g)?.length, 1); // the NAME constant is the only spelling
});

test("tactwell: 'This screen' headings read System settings", () => {
  assert.match(read("components/SettingsPanel.tsx"), /title="System settings"/);
  assert.match(read("components/Systems.tsx"), /deck-eyebrow">System settings</);
  assert.doesNotMatch(read("components/SettingsPanel.tsx") + read("components/Systems.tsx"), /"This screen"|>This screen</);
});

test("tactwell: the mark is flat ivory and sage from the tokens, in the sidebar and the desktop ring", () => {
  const mark = read("components/TactwellMark.tsx");
  assert.match(mark, /fill=\{T\.text\}/);
  assert.match(mark, /stroke=\{T\.sage\}/);
  const code = mark.replace(/\/\*[\s\S]*?\*\//g, ""); // the doc comment says "no gradient" on purpose
  assert.doesNotMatch(code, /#[0-9a-fA-F]{3,8}\b|gradient|filter/i);
  assert.match(read("App.tsx"), /<TactwellMark size=\{34\}/);
  const today = read("components/Today.tsx");
  assert.match(today, /<VitalRings [^>]*><TactwellMark /);
  assert.match(today, /<HudRings [^>]*><TactwellMark /);
  assert.match(today, /<Orb \{\.\.\.orbProps\} size=\{54\} \/>/); // the phone keeps the live orb by the greeting
});

test("tactwell: amber is sparse: one dot on the ring, bound to its arc or its real number", () => {
  assert.equal(read("components/HudRings.tsx").match(/T\.amber/g)?.length, 1);
  const vital = read("components/VitalRings.tsx");
  assert.equal(vital.match(/T\.amber/g)?.length, 1);
  assert.match(vital, /i === 0 && pct > 0 &&/);
});

// ---- the sample floor plan: a small made-up house ("more of an actual house")

type Arc = Extract<Shape, { kind: "door-arc" }>;
const arcsOf = (shapes: Shape[]) => shapes.filter((s): s is Arc => s.kind === "door-arc");
const clone = (): Plan => structuredClone(DEMO_PLAN);
const door = (plan: Plan, id: string) => plan.openings.find((o) => o.id === id)!;

test("sample plan: reads as a small house and passes every rule", () => {
  assert.deepEqual(checkPlan(), []);
  assert.deepEqual(DEMO_PLAN.rooms.map((r) => r.label), ["Living", "Kitchen", "Hall", "Bedroom", "Bath", "Bedroom 2"]);
  const [living, , hall, bedroom] = DEMO_PLAN.rooms; // Living | Hall | Bedroom left to right across the top
  assert.ok(living.x + living.w === hall.x && hall.x + hall.w === bedroom.x && living.y === 0 && bedroom.y === 0);
});

test("sample plan: every bedroom, the bath and the living room open off the hall; one front door; no Living-Bedroom door", () => {
  const pairs = DEMO_PLAN.openings.map((o) => `${o.kind}:${o.from}->${o.to}`);
  assert.deepEqual(pairs, ["door:living->hall", "open:living->kitchen", "door:bedroom->hall", "door:bath->hall", "door:bedroom2->hall", "door:hall->outside"]);
  assert.ok(!DEMO_PLAN.openings.some((o) => [o.from, o.to].sort().join() === "bedroom,living"));
  const arcs = arcsOf(planShapes());
  assert.equal(arcs.length, 5);
  assert.deepEqual(arcs.map(arcPath), [
    "M160 110A30 30 0 0 0 130 140", // into Living
    "M230 80A30 30 0 0 1 260 110", // into Bedroom
    "M230 140A30 30 0 0 1 260 170", // into Bath
    "M230 220A30 30 0 0 1 260 250", // into Bedroom 2
    "M180 300A30 30 0 0 1 210 270", // front door, into the Hall
  ]);
});

test("sample plan: walls are drawn around every room except doorways and windows, and no thresholds", () => {
  const shapes = planShapes();
  const walls = shapes.filter((s) => s.kind === "wall");
  assert.ok(walls.length > 10);
  assert.equal(shapes.filter((s) => s.kind === "window").length, DEMO_PLAN.windows.length);
  assert.equal(shapes.filter((s) => (s.kind as string) === "threshold").length, 0);
  // the front door's gap and the kitchen opening are not walled
  for (const id of ["front-door", "kitchen-opening"]) {
    const g = door(DEMO_PLAN, id).gap;
    for (const w of walls) if (w.kind === "wall" && w.seg.a.y === g.a.y && w.seg.b.y === g.a.y)
      assert.ok(Math.max(w.seg.a.x, w.seg.b.x) <= Math.min(g.a.x, g.b.x) || Math.min(w.seg.a.x, w.seg.b.x) >= Math.max(g.a.x, g.b.x), id);
  }
});

test("sample plan: the checker catches what would stop it reading as a house", () => {
  const livingToBedroom = clone(); // a doorway straight from Living to Bedroom
  livingToBedroom.openings.push({ id: "shortcut", from: "living", to: "bedroom", kind: "open", gap: { a: { x: 160, y: 20 }, b: { x: 160, y: 40 } } });
  assert.ok(checkPlan(livingToBedroom).some((x) => x.includes("Living and Bedroom")));
  const sideBySide = clone(); // no hall between them
  sideBySide.rooms[3].x = 160;
  assert.ok(checkPlan(sideBySide).length > 0);
  const noFront = clone(); // the front door walled over
  const shut = [...planShapes(noFront), { kind: "wall", seg: { a: { x: 180, y: 300 }, b: { x: 210, y: 300 } } } as Shape];
  assert.ok(checkPlan(noFront, shut).some((x) => x.includes("front-door is walled over")));
  const noBathDoor = clone();
  noBathDoor.openings = noBathDoor.openings.filter((o) => o.id !== "bath-door");
  const bad = checkPlan(noBathDoor);
  assert.ok(bad.some((x) => x.includes("Bath has no door to the hall")) && bad.some((x) => x.includes("Bath can't be reached")));
  const intoHall = clone(); // the bedroom door swung out into the hall
  Object.assign(door(intoHall, "bedroom-door"), { leaf: { x: 200, y: 110 }, swing: "hall" });
  assert.ok(checkPlan(intoHall).some((x) => x.includes("swings out into the hall")));
  const wrongSwing = clone(); // swing says Bedroom but the leaf points into the hall
  door(wrongSwing, "bedroom-door").leaf = { x: 200, y: 110 };
  assert.ok(checkPlan(wrongSwing).some((x) => x.includes("swings out of Bedroom")));
  const backDoor = clone(); // a second way in
  backDoor.openings.push({ id: "back", from: "kitchen", to: "outside", kind: "door", gap: { a: { x: 0, y: 180 }, b: { x: 0, y: 200 } }, hinge: { x: 0, y: 200 }, leaf: { x: 20, y: 200 }, swing: "kitchen" });
  assert.ok(checkPlan(backDoor).some((x) => x.includes("front door")));
  const hole = clone(); // a window that isn't on an outside wall
  hole.windows.push({ a: { x: 160, y: 20 }, b: { x: 160, y: 40 } });
  assert.ok(checkPlan(hole).length > 0);
  const sill = [...planShapes(), { kind: "threshold" } as unknown as Shape];
  assert.ok(checkPlan(DEMO_PLAN, sill).some((x) => x.includes("threshold")));
});

test("sample plan: synthetic only: no state, no API, not the real renderer", () => {
  const demo = read("components/DemoFloorPlan.tsx"), plan = read("demoPlan.ts");
  // React for its own play/pause state only: no api, no useBasil, no data hooks
  assert.deepEqual([...demo.matchAll(/^import .* from "(.+)";$/gm)].map((m) => m[1]), ["react", "../tokens", "../demoPlan"]);
  assert.doesNotMatch(demo, /fetch\(|useData|useBasil|\/api\//);
  assert.doesNotMatch(plan, /^import /m);
  assert.match(demo, /export default function DemoFloorPlan\(\)/); // no props: nothing of the house can be passed in
  for (const f of ["components/Floorplan.tsx", "components/HomeMap.tsx"]) assert.doesNotMatch(read(f), /demoPlan|DemoFloorPlan/);
  assert.match(read("components/HomePage.tsx"), /basil\.state\?\.hardware === "off" && <CardBoundary name="DemoFloorPlan"><DemoFloorPlan \/>/);
});

test("live demo: the story only touches the sample house's own rooms and doors, and ends with the house dark and shut", () => {
  const rooms = new Set(DEMO_PLAN.rooms.map((r) => r.id)), doors = new Set(DEMO_PLAN.openings.filter((o) => o.kind === "door").map((o) => o.id));
  for (const b of STORY) {
    for (const id of [...(b.on ?? []), ...(b.off ?? []), ...(b.motion ? [b.motion] : [])]) assert.ok(rooms.has(id), id);
    for (const id of [...(b.open ?? []), ...(b.shut ?? [])]) assert.ok(doors.has(id), id);
  }
  let s = demoStart();
  assert.deepEqual(s.lights, []);
  STORY.forEach((_, i) => { s = playBeat(s, i); });
  assert.deepEqual(s.lights, []);
  assert.equal(s.motion, null);
  assert.ok(!s.open.includes("front-door"));
  assert.deepEqual(playBeat(demoStart(), STORY.length), playBeat(demoStart(), 0)); // loops
  assert.equal(playBeat(demoStart(), 0).say, STORY[0].say);
});

test("live demo: a tap flips one light or one door and says so", () => {
  const on = toggleLight(demoStart(), "kitchen");
  assert.deepEqual(on.lights, ["kitchen"]);
  assert.equal(on.say, "You turned the Kitchen light on");
  assert.deepEqual(toggleLight(on, "kitchen").lights, []);
  const opened = toggleDoor(demoStart(), "front-door");
  assert.ok(opened.open.includes("front-door"));
  assert.equal(opened.say, "Front door opened");
  assert.equal(toggleDoor(demoStart(), "living-door").say, "Living door closed");
  assert.deepEqual(toggleDoor(demoStart(), "kitchen-opening"), demoStart());
});

test("live demo: a closed door lies across its doorway with no swing; an open one keeps its swing", () => {
  const all = DEMO_PLAN.openings.filter((o) => o.kind === "door").map((o) => o.id);
  assert.deepEqual(liveShapes(all), planShapes()); // all open = the drawing the checker passes
  const shut = liveShapes([]);
  assert.equal(shut.filter((x) => x.kind === "door-arc").length, 0);
  for (const o of DEMO_PLAN.openings.filter((x) => x.kind === "door")) {
    const leaf = shut.find((x): x is Extract<Shape, { kind: "door-leaf" }> => x.kind === "door-leaf" && x.door === o.id)!;
    const ends = [leaf.seg.a, leaf.seg.b].map((q) => `${q.x},${q.y}`).sort();
    assert.deepEqual(ends, [o.gap.a, o.gap.b].map((q) => `${q.x},${q.y}`).sort(), o.id);
  }
});

test("the product avatar is shown as Tact and stored as mark", () => {
  assert.match(read("components/AssistantCard.tsx"), /AVATAR_LABELS[^;]*mark: "Tact"/);
});

test("every avatar has a label and a drawing, and the badge files only draw", () => {
  assert.match(readFileSync(new URL("../vite.config.ts", import.meta.url), "utf8"), /assetsInlineLimit.*avatars/);
  const py = readFileSync(new URL("../../basil/assistant_choice.py", import.meta.url), "utf8");
  const ids = [.../AVATARS = \(([^)]*)\)/.exec(py)![1].matchAll(/"(\w+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, 12);
  const labels = /AVATAR_LABELS[^{]*=\s*\{([^}]*)\}/.exec(read("components/AssistantCard.tsx"))![1];
  const art = read("components/avatarArt.tsx");
  for (const id of ids) {
    assert.match(labels, new RegExp(`\\b${id}: "`));
    if (id === "mark" || art.includes(`  ${id}: `)) continue;
    assert.match(art, new RegExp(`import ${id} from "../assets/avatars/${id}.svg"`));
    const svg = read(`assets/avatars/${id}.svg`);
    assert.doesNotMatch(svg, /<metadata|xmlns:/i);
    assert.doesNotMatch(svg, /<script|<foreignObject|href=|url\(|@import|\son\w+=/i);
  }
});

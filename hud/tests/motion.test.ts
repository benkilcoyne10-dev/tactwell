import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { firstThing } from "../src/winddown.ts";
import { transit, countFrame, approach, settleSway, COUNT_MS, SETTLE_SEC } from "../src/motion.ts";
import { glide } from "../src/glide.ts";
import { isMorning, mayShowMoment, takeMoment, MOMENT_MS } from "../src/moment.ts";

// DESIGN.md "Motion": easings and durations come from the @theme motion tokens; UI arrives in under 300 ms; exits
// are quicker than arrivals; press feedback is a 0.97 scale; reduced motion stops everything.
const SRC = join(import.meta.dirname, "..", "src");
const CSS = readFileSync(join(SRC, "index.css"), "utf8");
const theme = CSS.slice(CSS.indexOf("@theme {"), CSS.indexOf("}", CSS.indexOf("@theme {")));
const outside = CSS.replace(theme, "");
const ms = (name: string) => Number(theme.match(new RegExp(`--dur-${name}:\\s*(\\d+)ms`))?.[1]);

test("motion tokens: UI under 300 ms, exits faster than arrivals", () => {
  for (const n of ["respond", "move", "arrive", "exit"]) assert.ok(ms(n) > 0 && ms(n) < 300, `--dur-${n}`);
  assert.ok(ms("exit") < ms("arrive"));
  assert.ok(ms("respond") <= ms("move") && ms("move") <= ms("arrive"));
});

test("no hand-written easing curves outside the tokens", () => {
  assert.deepEqual(outside.match(/cubic-bezier\([^)]*\)/g) ?? [], []);
  const bad: string[] = [];
  for (const f of readdirSync(join(SRC, "components")).filter((f) => f.endsWith(".tsx"))) {
    for (const m of readFileSync(join(SRC, "components", f), "utf8").matchAll(/cubic-bezier\([^)]*\)/g)) bad.push(`${f}: ${m[0]}`);
  }
  assert.deepEqual(bad, []);
});

test("one-shot UI animations in the stylesheet use the duration tokens", () => {
  const bad: string[] = [];
  for (const m of outside.matchAll(/animation:\s*([\w-]+)\s+(\d+)ms[^;]*;/g)) {
    if (!m[0].includes("infinite")) bad.push(m[0]);
  }
  assert.deepEqual(bad, []);
});

test("press feedback is a 0.97 scale", () => {
  assert.deepEqual(outside.match(/active:scale-\[(?!0\.97\])[^\]]+\]/g) ?? [], []);
  assert.match(outside, /\.btn \{[^}]*active:scale-\[0\.97\]/);
  assert.match(outside, /\.btn-primary \{[^}]*active:scale-\[0\.97\]/);
});

test("reduced motion stops every animation and transition", () => {
  assert.match(CSS, /@media \(prefers-reduced-motion: reduce\) \{\s*\*, \*::before, \*::after \{ animation-duration: 0\.01ms !important; transition-duration: 0\.01ms !important; \}/);
});

test("count up: from the old value to exactly the new one", () => {
  assert.equal(countFrame(10, 20, 0), 10);
  assert.ok(countFrame(10, 20, COUNT_MS / 2) > 15 && countFrame(10, 20, COUNT_MS / 2) < 20); // ease-out
  assert.equal(countFrame(10, 20, COUNT_MS * 3), 20);
  assert.equal(countFrame(20, 3, COUNT_MS), 3);
});

test("nothing new runs forever in the stylesheet", () => {
  const forever = [...CSS.matchAll(/animation:\s*([\w-]+)[^;]*\binfinite\b/g)].map((m) => m[1]).sort();
  assert.deepEqual(forever, ["ambient-drift", "beam-spin", "holo-sway", "mm-flow", "ring-ccw", "ring-cw"]);
});

test("screens use the stylesheet's movements, never their own", () => {
  // Guide.tsx (the public line's first-run guide) keeps its own small moves, off under prefers-reduced-motion
  const bad = readdirSync(join(SRC, "components")).filter((f) => f.endsWith(".tsx") && f !== "Guide.tsx")
    .filter((f) => /@keyframes|\banimation\s*:|\.animate\(/.test(readFileSync(join(SRC, "components", f), "utf8")));
  assert.deepEqual(bad, []);
});

test("a chart line redraws only after its data changed", () => {
  const spark = readFileSync(join(SRC, "components", "Sparkline.tsx"), "utf8");
  assert.match(spark, /className=\{changes \? "draw" : undefined\} pathLength=\{1\}/);
  assert.match(CSS, /\.draw \{ stroke-dasharray: 1; animation: draw var\(--dur-fill\)/);
});

test("a page opened from a tile grows out of it", () => {
  assert.match(readFileSync(join(SRC, "App.tsx"), "utf8"), /closest\?\.\("\.deck-card"\)[\s\S]{0,400}dataset\.vt = "grow"/);
  assert.match(CSS, /\[data-vt="grow"\]::view-transition-new\(page\) \{ animation-name: vt-grow;/);
});

test("going back shrinks into the tile, and the phone chat grows from the talk button", () => {
  const app = readFileSync(join(SRC, "App.tsx"), "utf8");
  assert.match(app, /t === root\.dataset\.home\) root\.dataset\.vt = "shrink";\s+root\.dataset\.home = tile \? tab : "";/);
  assert.match(app, /"chat-grow flex flex-col"/);
  assert.match(CSS, /\[data-vt="shrink"\]::view-transition-old\(page\) \{ animation-name: vt-shrink;/);
  assert.match(CSS, /\.chat-grow \{ animation: vt-grow/);
});

test("a closing sheet or drawer animates out, and closes either way", () => {
  let ran = 0;
  transit(() => ran++); // no browser here: applied at once
  assert.equal(ran, 1);
  for (const f of ["Sheet.tsx", "NotificationDrawer.tsx"])
    assert.match(readFileSync(join(SRC, "components", f), "utf8"), /const close = \(\) => transit\(/);
  assert.match(CSS, /::view-transition-old\(overlay\):only-child, ::view-transition-old\(drawer\):only-child \{ animation: vt-leave/);
});

test("Today's one thing sits above the week and the tiles", () => {
  const today = readFileSync(join(SRC, "components", "Today.tsx"), "utf8");
  for (const hero of ['<MissionOneThing ', 'name="OneThing"'])
    assert.ok(today.indexOf(hero) > 0 && today.indexOf(hero) < today.indexOf('name="WeekStrip"'), hero);
});

test("after 9 PM the top card shows the next morning's first event, and nothing in the daytime", () => {
  const ev = [{ start: "2026-12-13T14:00", title: "late" }, { start: "2026-12-13T09:40", title: "meditate" },
    { start: "2026-12-13T00:00", title: "all day", all_day: true }];
  assert.equal(firstThing(ev, new Date("2026-12-12T21:30"))?.title, "meditate");
  assert.equal(firstThing(ev, new Date("2026-12-13T02:00"))?.title, "meditate");
  assert.equal(firstThing(ev, new Date("2026-12-12T15:00")), null);
  assert.equal(firstThing(ev, new Date("2026-12-11T22:00")), null); // nothing the next morning
});

test("the Tasks page's tile numbers count when they change", () => {
  const tasks = readFileSync(join(SRC, "components", "Tasks.tsx"), "utf8");
  assert.equal(tasks.match(/<CountUp value=\{t\.n\} \/>/g)?.length, 2);
});

test("the Missions page's counts move when they change", () => {
  const m = readFileSync(join(SRC, "components", "MissionControl.tsx"), "utf8");
  for (const n of ["r.n", "t.n"]) assert.ok(m.includes(`<CountUp value={${n}} />`), n);
});

test("Basil's states fade into each other and fully arrive", () => {
  let v = 0;
  v = approach(v, true);
  assert.ok(v > 0 && v < 1); // no jump
  for (let i = 0; i < 60; i++) v = approach(v, true);
  assert.equal(v, 1);
  for (let i = 0; i < 60; i++) v = approach(v, false);
  assert.equal(v, 0); // nothing left drawn
  assert.equal(approach(0, true, 1), 1); // reduced motion: at once
});

test("Today's big clock never wraps: it shrinks with its column", () => {
  const today = readFileSync(join(SRC, "components", "Today.tsx"), "utf8");
  // the rest view is its own container and the time is sized in its units, at rest and once "More" is open
  assert.match(today, /<section aria-label="Right now" className=\{`@container /);
  assert.match(today, /num mt-3 whitespace-nowrap [^>]*"text-\[length:min\(96px,30cqw\)\]" : "text-\[length:min\(260px,30cqw\)\]"/);
});

test("Basil settles when done: one wobble that ends exactly at rest", () => {
  assert.equal(settleSway(0), 0); // starts where he was, no jump
  assert.ok(Math.abs(settleSway(0.14)) > 0.03);
  assert.equal(settleSway(SETTLE_SEC), 0);
  assert.equal(settleSway(Infinity), 0); // never spoke: nothing to settle
});

test("Basil travels between pages: one leaf is named, the page's own before the chat's, only for a page change", () => {
  const leaf = (width: number, page = false) => ({ style: { viewTransitionName: "" }, closest: () => (page ? {} : null),
    getBoundingClientRect: () => ({ width, top: 10, bottom: 100 }) });
  const chat = leaf(64), hero = leaf(52, true), hidden = leaf(0, true);
  let shown = [chat, hidden, hero];
  const named = () => [chat, hidden, hero].map((l) => l.style.viewTransitionName).join(",");
  const seen: string[] = [];
  const g = globalThis as Record<string, unknown>;
  g.window = { innerHeight: 800, matchMedia: () => ({ matches: false }) };
  g.document = {
    querySelectorAll: () => shown,
    startViewTransition: (cb: () => void) => { seen.push(named()); cb(); seen.push(named()); },
  };
  try {
    transit(() => { shown = [chat]; hero.style.viewTransitionName = ""; }, true); // to a page with no leaf of its own
    assert.deepEqual(seen, [",,leaf", "leaf,,"]);
    seen.length = 0;
    shown = [chat, hidden, hero];
    transit(() => {}, true); // the chat's leftover name is dropped: never two
    assert.deepEqual(seen, [",,leaf", ",,leaf"]);
    hero.style.viewTransitionName = "";
    seen.length = 0;
    transit(() => {}); // a sheet closing leaves the leaf alone
    assert.deepEqual(seen, [",,", ",,"]);
  } finally {
    delete g.window;
    delete g.document;
  }
});

test("a row that moved up slides from where it was; new rows and reduced motion don't", () => {
  const moves: string[] = [];
  const row = (id: string, offsetTop: number) => ({ dataset: { glide: id }, offsetTop,
    animate: (k: { transform: string }[]) => moves.push(`${id} ${k[0].transform}`) });
  let rows = [row("1", 0), row("2", 80)];
  const box = { offsetTop: 0, querySelectorAll: () => rows } as unknown as HTMLElement;
  const g = globalThis as Record<string, unknown>;
  g.getComputedStyle = () => ({ getPropertyValue: () => "" });
  const tops = new Map<string, number>();
  try {
    glide(box, tops, false); // first paint: nothing moves
    rows = [row("2", 0), row("3", 80)];
    glide(box, tops, false); // the first task was finished
    assert.deepEqual(moves, ["2 translateY(80px)"]);
    assert.deepEqual([...tops.keys()], ["2", "3"]);
    rows = [row("3", 0)];
    glide(box, tops, true); // reduced motion or a hidden screen
    assert.equal(moves.length, 1);
  } finally {
    delete g.getComputedStyle;
  }
});

test("a signature moment: under three seconds, once a day", () => {
  assert.ok(MOMENT_MS < 3000);
  const kept = new Map<string, string>();
  const store = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) };
  assert.equal(takeMoment("Sat", store), true);
  assert.equal(takeMoment("Sat", store), false);
  assert.equal(takeMoment("Sun", store), true);
  assert.equal(takeMoment("Mon", { getItem: () => { throw new Error("blocked"); }, setItem: () => {} }), false);
});

test("good morning: once a day, its own count, mornings only", () => {
  const kept = new Map<string, string>();
  const store = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) };
  assert.equal(takeMoment("Sat", store, "morning"), true);
  assert.equal(takeMoment("Sat", store, "morning"), false);
  assert.equal(takeMoment("Sat", store), true); // a milestone the same day still gets its moment
  assert.deepEqual([4, 5, 11, 12].map(isMorning), [false, true, true, false]);
});

test("a wall tablet shows a moment only on a real yes that he is alone there", async () => {
  const asked: string[] = [];
  const say = (alone: unknown) => async (path: string) => (asked.push(path), { alone });
  assert.equal(await mayShowMoment("", say(false)), true); // his phone or PC: no question asked
  assert.deepEqual(asked, []);
  assert.equal(await mayShowMoment("living room", say(true)), true);
  assert.equal(await mayShowMoment("living room", say(false)), false);
  assert.equal(await mayShowMoment("living room", say(undefined)), false);
  assert.equal(await mayShowMoment("living room", () => Promise.reject(new Error("offline"))), false);
  assert.equal(asked[0], "/api/station/alone?room=living%20room");
});

test("Plan: finished steps slide away and the counts count", () => {
  const plan = readFileSync(join(SRC, "components", "FreshStart.tsx"), "utf8");
  assert.match(plan, /useGlide<HTMLUListElement>/);
  assert.match(plan, /<li data-glide=\{i\.key\}/);
  assert.match(plan, /<CountUp value=\{pr\.done\}/);
});

test("Connections and Activity: counts count and rows slide", () => {
  const read = (f: string) => readFileSync(join(SRC, "components", f), "utf8");
  assert.match(read("Mcp.tsx"), /<CountUp value=\{t\.n\} \/>/);
  for (const f of ["BluetoothCard.tsx", "Notifications.tsx"]) {
    assert.match(read(f), /<ul ref=\{rows\}/);
    assert.match(read(f), /data-glide=/);
  }
});

test("the Basil page: what he's learning counts, the team's jobs slide", () => {
  const read = (f: string) => readFileSync(join(SRC, "components", f), "utf8");
  assert.match(read("MindCard.tsx"), /<CountUp value=\{c\.rows\.length\} \/>/);
  assert.match(read("Team.tsx"), /<ul ref=\{workRows\}>/);
  assert.match(read("Team.tsx"), /<li data-glide=\{w\.id\}/);
});

test("the Waiting list's counts count and its rows slide", () => {
  const w = readFileSync(join(SRC, "components", "Waiting.tsx"), "utf8");
  assert.match(w, /<CountUp value=\{open\} \/>/);
  assert.match(w, /useGlide<HTMLUListElement>/);
  assert.match(w, /<li key=\{r\.id\} data-glide=\{r\.id\}/);
});

test("Skills: the on count counts and the tiles slide", () => {
  const s = readFileSync(join(SRC, "components", "Skills.tsx"), "utf8");
  assert.match(s, /<CountUp value=\{on\} \/>/);
  assert.match(s, /<ul ref=\{tiles\}/);
  assert.match(s, /<li key=\{s\.name\} data-glide=\{s\.name\}/);
});

test("Roadmap and the security card: their counts count", () => {
  const read = (f: string) => readFileSync(join(SRC, "components", f), "utf8");
  assert.match(read("Roadmap.tsx"), /<CountUp value=\{data\.done\} \/>/);
  assert.match(read("SecurityCard.tsx"), /<CountUp value=\{v\.clear\} \/>/);
});

test("an empty room holds the station still: loops pause, entrances don't, and the orb stops drawing", () => {
  const rule = CSS.match(/\.still :is\(([^)]*)\) \{ animation-play-state: paused; \}/);
  assert.ok(rule);
  for (const loop of [".ambient-drift", ".ring-cw", "animate-pulse"]) assert.ok(rule[1].includes(loop), loop);
  assert.ok(!rule[1].includes("rise"));
  assert.match(readFileSync(join(SRC, "components", "Ambient.tsx"), "utf8"), /seen\.live && !seen\.present && !basil\.speaking/);
  assert.match(readFileSync(join(SRC, "components", "Orb.tsx"), "utf8"), /closest\("\.still"\)/);
});

test("Us and Links: their numbers count", () => {
  const read = (f: string) => readFileSync(join(SRC, "components", f), "utf8");
  assert.match(read("Us.tsx"), /<CountUp value=\{us\.days_together \+ 1\} \/>/);
  assert.match(read("Us.tsx"), /<CountUp value=\{data\.items\.length\} \/>/);
  assert.match(read("Links.tsx"), /<CountUp value=\{b\.count\} \/>/);
});

test("the station's status line, weather, caption and needs chips read from across the room", () => {
  const home = readFileSync(join(SRC, "components", "StationHome.tsx"), "utf8");
  for (const cls of ["gap-2 text-[16px] text-faint", "text-[21px] leading-snug text-dim", '"text-[28px] text-text" : "text-[22px] text-dim"']) assert.ok(home.includes(cls), cls);
  assert.equal((home.match(/chip chip-(?:warn|glow)[^"]*text-\[17px\]/g) ?? []).length, 3);
});

test("Health: readiness, tiles, facts and food count; the gauge takes the fill timing", () => {
  const h = readFileSync(join(SRC, "components", "Health.tsx"), "utf8");
  for (const v of ['score ?? "–"', "value", 'value == null ? "–" : fmt(value)', 'f.calories ?? "?"']) assert.ok(h.includes(`<CountUp value={${v}} />`), v);
  assert.ok(h.includes("stroke-dashoffset 700ms var(--ease-out)"));
});

test("Missions: project files slide and count; the hours bars fill by transform", () => {
  const m = readFileSync(join(SRC, "components", "MissionControl.tsx"), "utf8");
  assert.match(m, /data-glide=\{p\.slug\}/);
  assert.match(m, /<CountUp value=\{p\.tasks\} \/>/);
  const h = readFileSync(join(SRC, "components", "MissionHours.tsx"), "utf8");
  assert.match(h, /translateX\(\$\{Math\.round\(g\.fill \* 100\) - 100\}%\)/);
  assert.ok(!h.includes("transition-[width]"));
});

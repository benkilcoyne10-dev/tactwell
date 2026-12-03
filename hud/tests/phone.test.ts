import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { NAV_KEY, navStep, sameView, viewIn, withView, type View } from "../src/phoneNav.ts";
import { isTextEntry, nearBottom } from "../src/phoneInput.ts";
import { notInFlight } from "../src/outbox.ts";

// The Tactwell phone round (Dec 2 2026): Android Back, the keyboard, sending once, the offline page and the routine
// tiles. These run without a phone; the Pixel smoke sheet in package 31 is where each is checked for real.
const ROOT = join(import.meta.dirname, "..");
const read = (f: string) => readFileSync(join(ROOT, f), "utf8");

// ---- Back

test("phone nav: a view rides in history.state beside what was there, and junk reads as no view", () => {
  const v: View = { tab: "Today", chat: false };
  const st = withView({ keep: 1 }, v);
  assert.deepEqual(st, { keep: 1, [NAV_KEY]: { tab: "Today", chat: false } });
  assert.deepEqual(viewIn(st), v);
  for (const junk of [null, undefined, 3, "x", {}, { [NAV_KEY]: null }, { [NAV_KEY]: { tab: "", chat: false } }, { [NAV_KEY]: { tab: "Today", chat: "no" } }])
    assert.equal(viewIn(junk), null);
  assert.deepEqual(withView(null, v), { [NAV_KEY]: v });
  assert.ok(sameView(v, { ...v }) && !sameView(v, { ...v, chat: true }) && !sameView(v, null));
});

test("phone nav: push on a new view, none on the same one, consume Back's view, never push on a wall station", () => {
  const today = { tab: "Today", chat: false }, chat = { tab: "Today", chat: true };
  assert.equal(navStep(today, today, null, false), "none");
  assert.equal(navStep(today, chat, null, false), "push");
  assert.equal(navStep(chat, today, today, false), "popped");
  assert.equal(navStep(chat, { tab: "Home", chat: false }, today, false), "push"); // a stale popped view doesn't swallow a real move
  assert.equal(navStep(today, chat, null, true), "none");
});

/** A browser history in miniature, driven the way App.tsx drives the real one. */
function phone(start: View) {
  const stack = [withView(null, start)];
  let at = 0, view = start, popped: View | null = null;
  const go = (next: View) => {
    const step = navStep(view, next, popped, false);
    view = next; popped = null;
    if (step === "push") { stack.splice(at + 1); stack.push(withView(null, next)); at++; }
  };
  const back = () => {
    if (at === 0) return "left the app";
    at--;
    const v = viewIn(stack[at]);
    if (v && !sameView(v, view)) { popped = v; go(v); }
    return view;
  };
  return { go, back, get view() { return view; }, get depth() { return stack.length; } };
}

test("phone nav: Today → Assistant → Home → Today, then Back walks it in reverse", () => {
  const p = phone({ tab: "Today", chat: false });
  p.go({ tab: "Today", chat: true });   // the Assistant
  p.go({ tab: "Home", chat: false });   // Home, from the More sheet
  p.go({ tab: "Today", chat: false });  // back to Today by its tab
  assert.equal(p.depth, 4);
  assert.deepEqual(p.back(), { tab: "Home", chat: false });
  assert.deepEqual(p.back(), { tab: "Today", chat: true });
  assert.deepEqual(p.back(), { tab: "Today", chat: false });
  assert.equal(p.back(), "left the app");
  assert.equal(p.depth, 4); // Back pushed nothing on the way
});

test("phone nav: App.tsx keeps history.state, pushes on change and restores without a view transition", () => {
  const app = read("src/App.tsx");
  assert.doesNotMatch(app, /history\.replaceState\(null/);
  assert.match(app, /history\.replaceState\(history\.state,/);
  assert.match(app, /history\.pushState\(withView\(null, next\)/);
  assert.match(app, /addEventListener\("popstate", onPop\)/);
  const onPop = app.slice(app.indexOf("const onPop"), app.indexOf('addEventListener("popstate"'));
  assert.match(onPop, /setTabState\(v\.tab as Tab\)/);
  assert.match(onPop, /setMobileChat\(v\.chat\)/);
  assert.doesNotMatch(onPop, /setTab\(/); // setTab runs a view transition and would push again
});

// ---- the keyboard

test("phone keyboard: text boxes count, buttons and read-only boxes don't", () => {
  assert.ok(isTextEntry({ tagName: "INPUT", type: "text" }));
  assert.ok(isTextEntry({ tagName: "input", type: "" }));
  assert.ok(isTextEntry({ tagName: "TEXTAREA" }));
  assert.ok(isTextEntry({ tagName: "DIV", isContentEditable: true }));
  for (const el of [null, { tagName: "BUTTON" }, { tagName: "INPUT", type: "checkbox" }, { tagName: "INPUT", type: "range" }, { tagName: "INPUT", type: "text", readOnly: true }, { tagName: "TEXTAREA", disabled: true }])
    assert.equal(isTextEntry(el), false, JSON.stringify(el));
});

test("phone keyboard: the chat follows the newest message only when already near the end", () => {
  assert.ok(nearBottom(920, 400, 1400));
  assert.ok(nearBottom(1000, 400, 1400));
  assert.ok(!nearBottom(500, 400, 1400));
  assert.ok(nearBottom(880, 400, 1400, 120) && !nearBottom(880, 400, 1400, 100));
});

test("phone keyboard: the page resizes for the keyboard, the tab bar steps aside, the composer is labeled", () => {
  assert.match(read("index.html"), /name="viewport" content="[^"]*interactive-widget=resizes-content/);
  const app = read("src/App.tsx");
  assert.match(app, /const typing = usePhoneTyping\(\)/);
  assert.match(app, /aria-label="Main">/);
  assert.match(app, /lg:hidden \$\{typing \? "hidden" : ""\}/);
  const chat = read("src/components/Console.tsx");
  assert.match(chat, /enterKeyHint="send"/);
  assert.match(chat, /aria-label="Send"/);
  assert.match(chat, /visualViewport/);
  assert.match(chat, /<Avatar size=\{24\}/); // the chosen look; "mark" draws the same TactwellMark
  assert.match(read("src/usePhoneTyping.ts"), /\(pointer: coarse\)/);
});

// ---- sending once

test("phone send: a message already going out by HTTP isn't sent again by the socket", () => {
  const box = [{ id: "a" }, { id: "b" }, { id: "c" }] as Parameters<typeof notInFlight>[0];
  assert.deepEqual(notInFlight(box, new Set(["b"])).map((i) => i.id), ["a", "c"]);
  assert.equal(notInFlight(box, new Set()), box);
  const basil = read("src/useBasil.ts");
  assert.match(basil, /notInFlight\(/);
  assert.match(basil, /httpRef\.current\.delete\(item\.id\)/);
});

// ---- offline

test("phone offline: the offline page names which side is down and shows nothing from the day", () => {
  const sw = read("public/sw.js");
  assert.match(sw, /navigator\.onLine === false/);
  assert.match(sw, /This phone is offline/);
  assert.match(sw, /Tactwell is out of reach/);
  assert.match(sw, /nothing from your day is shown here/);
  assert.doesNotMatch(sw, /caches\.put\([^)]*\/api\//); // API answers are never cached
});

// ---- routine tiles

test("routine tiles: the grid drops columns as it narrows and names never break mid-word", () => {
  const p = read("src/components/Protocols.tsx");
  assert.match(p, /grid-cols-\[repeat\(auto-fill,minmax\(max\(8\.5rem,/);
  assert.match(p, /min-w-0/);
  assert.match(p, /\[word-break:normal\]/);
  assert.match(p, /\[overflow-wrap:normal\]/);
  assert.doesNotMatch(p, /break-all|break-words|\[overflow-wrap:anywhere\]/);
});

test("routine tiles: the column count that grid rule gives at phone, side-panel and wide widths", () => {
  // CSS auto-fill: as many tracks of the minimum as fit with 0.5rem gaps; the minimum is the larger of 8.5rem and a
  // fifth of the row. Worked here in px (1rem = 16px) so a change to the rule shows up as a changed count.
  const cols = (w: number) => { const min = Math.max(136, (w - 32) / 5); return Math.max(1, Math.floor((w + 8) / (min + 8))); };
  assert.deepEqual([280, 320, 360, 440, 600, 760, 1000].map(cols), [2, 2, 2, 3, 4, 5, 5]);
  // a tile is never narrower than 8.5rem, so "Goodnight" (about 5rem at text-sm) fits on one line inside its padding
  for (const w of [280, 320, 360, 440, 600]) assert.ok((w - 8 * (cols(w) - 1)) / cols(w) >= 136, String(w));
});

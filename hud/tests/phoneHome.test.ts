import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { nextStep, snooze, steps } from "../src/phoneHome.ts";
import { CANCEL_PX, GIVE_UP_MS, HEARD0, HOLD_MS, hear, onRelease, slidOff, verdict, type Heard } from "../src/talk.ts";
import { swipeEnd } from "../src/motion.ts";
import { CAPTURE, HOLD_AFTER_MS, downNow, split } from "../src/outbox.ts";

const NOW = new Date(2026, 10, 27, 9, 0).getTime();
const at = (min: number) => new Date(NOW + min * 60_000).toISOString();
const feed = (over: object = {}) => ({
  now: at(0), user_name: "Sam", fresh: null, calendar: { provider: "google", events: [] }, inbox: { count: 0, proposals: 0, top: [] },
  tasks_waiting: [], reminders: [], loops_overdue: [], presence: { state: "home" }, ...over,
}) as unknown as Parameters<typeof steps>[0];
const ev = (id: string, min: number, title = "Dentist") => ({ id, title, start: at(min), end: at(min + 60) });
const plan = { next: { key: "movers", title: "Call two movers", first_action: "Ring the first one", why: "", minutes: 10, due: "", days_left: null, link: "" }, progress: { done: 1, total: 4, open: 3 }, days_in: 2 };

test("the one next step: an event about to start beats an answer, a reminder, a one-tap move and the plan", () => {
  const f = feed({ calendar: { provider: "google", events: [ev("late", 300), ev("soon", 30)] },
    tasks_waiting: [{ id: 4, title: "Movers", question: "Which quote?", default_answer: "" }],
    reminders: [{ id: 7, text: "Take the bins out", due: at(20) }],
    suggest: [{ key: "lift", icon: "gym", text: "Log the lift", detail: "", tab: "Health", action: { post: "/api/x", body: { a: 1 } } }], fresh: plan });
  assert.deepEqual(steps(f, NOW).map((s) => s.key.split(":")[0]), ["ev", "ask", "rem", "tap", "plan", "ev"]);
  assert.equal(steps(f, NOW)[0].label, "Starts in 30 min");
  assert.equal(steps(f, NOW).at(-1)!.label, "Next today");
  assert.deepEqual(steps(f, NOW)[4].done, { label: "Done", post: "/api/fresh-start/movers", body: { status: "done" } });
});

test("demo events, all-day ones and old reminders are never the next step", () => {
  assert.deepEqual(steps(feed({ calendar: { provider: "fixture", events: [ev("a", 10)] } }), NOW), []);
  assert.deepEqual(steps(feed({ calendar: { provider: "google", events: [{ ...ev("a", 10), all_day: true }, ev("b", -30)] }, reminders: [{ id: 1, text: "x", due: at(-600) }] }), NOW), []);
  assert.equal(nextStep(null, NOW, {}), null);
});

test("Not now puts one step away for a while and the next one takes its place", () => {
  const f = feed({ tasks_waiting: [{ id: 4, title: "Movers", question: "", default_answer: "" }], fresh: plan });
  const away = snooze({ old: NOW - 1 }, "ask:4", NOW + 1000, NOW);
  assert.deepEqual(away, { "ask:4": NOW + 1000 }); // what ran out is dropped
  assert.equal(nextStep(f, NOW, {})!.key, "ask:4");
  assert.equal(nextStep(f, NOW, away)!.key, "plan:movers");
  assert.equal(nextStep(f, NOW + 2000, away)!.key, "ask:4");
});

const say = (h: Heard, level: number, ms: number) => { for (let t = 0; t < ms; t += 85) h = hear(h, level, 85); return h; };

test("a tapped talk sends at the pause, waits through a short breath, and closes when nobody speaks", () => {
  let h = say(HEARD0, 0.004, 500);
  h = say(h, 0.12, 1200);
  assert.equal(verdict(h, false), null);
  h = say(h, 0.004, 700); // a breath
  assert.equal(verdict(h, false), null);
  h = say(say(h, 0.12, 600), 0.004, 1500);
  assert.equal(verdict(h, false), "send");
  assert.equal(verdict(h, true), null); // held: the finger decides
  assert.equal(verdict(say(HEARD0, 0.004, GIVE_UP_MS + 100), false), "close");
  assert.equal(verdict(say(HEARD0, 0.004, 61_000), true), "close"); // never open for ever
});

test("a noisy room raises the bar instead of counting as speech", () => {
  let h = HEARD0;
  for (let l = 0.004; l < 0.02; l += 0.0004) h = say(h, l, 340); // a fan spins up
  const before = h.speechMs;
  h = say(h, 0.02, 3000);
  assert.ok(h.speechMs - before < 200, `${h.speechMs - before}`);
});

test("letting go: a hold sends, a quick tap or a mic with no sound yet keeps listening, sliding off cancels", () => {
  assert.equal(onRelease(HOLD_MS + 1, true), "send");
  assert.equal(onRelease(HOLD_MS - 1, true), "keep");
  assert.equal(onRelease(5000, false), "keep");
  assert.equal(slidOff(0, -(CANCEL_PX + 1)), true);
  assert.equal(slidOff(30, 40), false);
});

test("a swipe needs distance or speed", () => {
  assert.equal(swipeEnd(130, 900), true);
  assert.equal(swipeEnd(-60, 70), true);
  assert.equal(swipeEnd(60, 600), false);
});

test("PC away: says which side is off, since when, and what happens to what you write", () => {
  assert.equal(downNow(false, null, NOW, 0).title, "This phone is offline");
  const pc = downNow(true, NOW - 60_000, NOW, 2);
  assert.equal(pc.title, "Your PC is off or asleep");
  assert.match(pc.detail, /^Last reached at 8:59\s?AM\. 2 things you wrote will go when it's back\. .*Tailscale/);
  assert.match(downNow(true, null, NOW, 0).detail, /^What you write waits here/);
});

test("a caught thought is sent however late; a command that old is held for a tap", () => {
  const old = NOW - HOLD_AFTER_MS - 1;
  const { send, held } = split([{ id: "a", text: `${CAPTURE}buy tape`, ts: old }, { id: "b", text: "lights off", ts: old }], NOW);
  assert.deepEqual([send.map((s) => s.id), held.map((s) => s.id)], [["a"], ["b"]]);
});

test("the talk button: the mic opens inside the press, never stays open behind the user, and approvals come first", () => {
  const src = (f: string) => readFileSync(join(import.meta.dirname, "..", "src", f), "utf8");
  const talk = src("useTalk.ts"), app = src("App.tsx");
  assert.match(src("recorder.ts"), /export function openMic[^]*?new AudioContext\(\);[^]*?getUserMedia/); // made before the wait
  assert.match(talk, /visibilitychange", away/);
  assert.match(talk, /setPointerCapture/);
  assert.match(app, /if \(pendingN\) talk\.close\(\)/);
  assert.match(src("components/TalkButton.tsx"), /\{\.\.\.talk\.press\}/);
  assert.match(src("useTalk.ts"), /\/api\/voice\?[^`]*&pressed=1`/); // a press, not hands-free listening: it always gets an answer
  assert.match(src("components/PhoneHome.tsx"), /"\/api\/handled\/own"/);
  assert.match(src("components/TokenGate.tsx"), /if \(wrong\) \{ setText\(t\);/); // the clipboard is already empty
});

test("a phone shows what was handled once: the top card leaves its own lines to the phone's list, and the talk screen has a sideways layout", () => {
  const src = (f: string) => readFileSync(join(import.meta.dirname, "..", "src", f), "utf8");
  assert.match(src("components/Today.tsx"), /<HandledCard version=\{basil\.version\} own=\{!phone\} \/>/);
  assert.match(src("components/HandledCard.tsx"), /const mine = own && data \? data\.own : \[\];/);
  assert.doesNotMatch(src("components/HandledCard.tsx"), /data\.own\.(map|length)/);
  assert.match(src("index.css"), /@media \(max-height: 520px\) \{\s*\.talk-x/);
  for (const c of ["talk-x", "talk-orb", "talk-words"]) assert.ok(src("components/TalkSheet.tsx").includes(c), c);
});

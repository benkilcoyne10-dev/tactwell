import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { type LocalFirst, firstRunSteps, hardwareLine, mmss, onlineRows, pickLine, progressLine, restartLine, setupStep, togglePack } from "../src/packs.ts";
import { landingTab, visibleTabs } from "../src/packtabs.ts";

const TABS = [{ key: "Today" }, { key: "Home" }, { key: "Tasks" }, { key: "Health" }, { key: "Connections" }];
const pack = (title: string, on: boolean) => ({ id: title, title, blurb: "", includes: [], on });

test("packs: a skipped pack's pages are gone; nothing is hidden before a pick", () => {
  assert.deepEqual(visibleTabs(TABS, ["Home", "Tasks"]).map((t) => t.key), ["Today", "Health", "Connections"]);
  assert.equal(visibleTabs(TABS, []).length, 5);
  assert.equal(visibleTabs(TABS, undefined).length, 5);
  assert.equal(visibleTabs(TABS, null).length, 5);
});

test("packs: a saved page that's now hidden opens on Today", () => {
  assert.equal(landingTab("Health", ["Health"]), "Today");
  assert.equal(landingTab("Health", ["Home"]), "Health");
  assert.equal(landingTab("Health", undefined), "Health");
});

test("packs: pick any of them, and say the pick in plain words", () => {
  assert.deepEqual(togglePack([], "fitness"), ["fitness"]);
  assert.deepEqual(togglePack(["fitness", "home_voice"], "fitness"), ["home_voice"]);
  assert.equal(pickLine([pack("Home by voice", false), pack("Fitness", false)]), "No packs: just the basics");
  assert.equal(pickLine([pack("Home by voice", false), pack("Fitness", true)]), "Fitness");
  assert.equal(pickLine([pack("Home by voice", true), pack("Life admin", true), pack("Fitness", true)]),
    "Home by voice, Life admin and Fitness");
});

test("packs: the online list puts what's set up first and counts it", () => {
  const rows = [{ name: "Claude", what: "", on: false }, { name: "Weather", what: "", on: true }];
  const out = onlineRows(rows);
  assert.deepEqual(out.rows.map((r) => r.name), ["Weather", "Claude"]);
  assert.equal(out.line, "1 thing set up to go online. Everything else stays on this PC.");
  assert.equal(onlineRows([rows[0]]).line, "Nothing is set up to go online. Everything stays on this PC.");
  assert.deepEqual(onlineRows(undefined).rows, []);
});

test("packs: first run goes model setup, pick, then try a sample; no sample step when nothing was picked", () => {
  assert.deepEqual(firstRunSteps(2), ["local", "packs", "try"]);
  assert.deepEqual(firstRunSteps(0), ["local", "packs"]);
});

test("packs: a restart is asked for only by name, and not at all when the pick already applies", () => {
  assert.equal(restartLine([]), "");
  assert.equal(restartLine(undefined), "");
  assert.equal(restartLine(["House rules"]), "Restart to finish switching House rules.");
  assert.equal(restartLine(["House rules", "Documents in", "Training log"]),
    "Restart to finish switching House rules, Documents in and Training log.");
});

test("packs: the sample rest timer reads as minutes and seconds", () => {
  assert.equal(mmss(90), "1:30");
  assert.equal(mmss(5), "0:05");
  assert.equal(mmss(0), "0:00");
});

test("packs: the sample cards show only inside the first-run card, and each one says it is sample data", () => {
  const read = (f: string) => readFileSync(new URL(`../src/components/${f}`, import.meta.url), "utf8");
  const users = readdirSync(new URL("../src/components/", import.meta.url)).filter((f) => read(f).includes("PackSamples"));
  assert.deepEqual(users.sort(), ["FirstRun.tsx", "PackSamples.tsx"]);  // not Today, not Settings
  assert.match(read("FirstRun.tsx"), /const open = !!data && step !== "done" && \(data\.show_picker \|\| step === "try"\);/);
  assert.match(read("FirstRun.tsx"), /if \(!open\) return null;/);  // guide off: draws nothing
  assert.match(read("PackSamples.tsx"), /Sample data/);
  assert.doesNotMatch(read("PackSamples.tsx"), /new Audio|\.play\(|speechSynthesis/);  // the rest timer is silent
});

const QWEN = { model: "qwen3:4b-instruct-2507-q4_K_M", gb: 2.5 };
const first = (o: Partial<LocalFirst>): LocalFirst => ({ ok: false, online: [], ...o });

test("setup: this PC in one plain line, and nothing when it wasn't read", () => {
  assert.equal(hardwareLine({ known: true, gpu: "NVIDIA GeForce RTX 4070", vram_gb: 12, ram_gb: 31.9, disk_free_gb: 40.2, disk: "D:\\" }),
    "NVIDIA GeForce RTX 4070 (12 GB) · 32 GB memory · 40 GB free on D:\\");
  assert.equal(hardwareLine({ known: true, gpu: null, ram_gb: 15.8, disk_free_gb: null }), "No separate graphics card · 16 GB memory");
  assert.equal(hardwareLine({ known: false }), "");
  assert.equal(hardwareLine(undefined), "");
});

test("setup: progress is percent and speed, and blank until the size is known", () => {
  assert.equal(progressLine({ percent: 42, mbps: 12.34 }), "42% · 12.3 MB a second");
  assert.equal(progressLine({ percent: 100, mbps: 0 }), "100%");
  assert.equal(progressLine({ percent: -1 }), "");
  assert.equal(progressLine(undefined), "");
});

test("setup: no Ollama offers the install, and says nothing downloads before the click", () => {
  const s = setupStep(first({ ollama: "missing", can_install: true }));
  assert.deepEqual([s.kind, s.working], ["install", false]);
  assert.match(s.line, /Nothing downloads until you press Install/);
  assert.equal(setupStep(first({ ollama: "missing", can_install: false })).kind, "none"); // not this PC: no button
  const failed = setupStep(first({ ollama: "missing", can_install: true, install: { status: "failed", say: "The installer isn't signed by Ollama, so it wasn't run." } }));
  assert.deepEqual([failed.kind, failed.warn], ["install", "The installer isn't signed by Ollama, so it wasn't run."]);
});

test("setup: an install under way shows how far it is, then gets out of the way", () => {
  const s = setupStep(first({ ollama: "missing", can_install: true, install: { status: "downloading", say: "Downloading Ollama from ollama.com.", percent: 30, mbps: 8 } }));
  assert.deepEqual(s, { kind: "installing", working: true, warn: "", line: "Downloading Ollama from ollama.com. 30% · 8.0 MB a second" });
  assert.equal(setupStep(first({ can_install: true, install: { status: "installing", say: "Installing Ollama. This takes a minute or two.", percent: 100 } })).line,
    "Installing Ollama. This takes a minute or two.");
  assert.equal(setupStep(first({ ollama: "missing", can_install: true, install: { status: "done" } })).kind, "none");
});

test("setup: no model offers the download, and a short disk blocks it with the reason", () => {
  const s = setupStep(first({ ollama: "answering", recommend: QWEN }));
  assert.deepEqual([s.kind, s.warn], ["download", ""]);
  assert.match(s.line, /^About 2\.5 GB from Ollama's library/);
  const short = setupStep(first({ ollama: "answering", recommend: QWEN, pull_block: "Not enough free space to download it." }));
  assert.deepEqual([short.kind, short.line, short.warn], ["download", "", "Not enough free space to download it."]);
  const again = setupStep(first({ ollama: "answering", recommend: QWEN, pull: { status: "failed", error: "The connection kept dropping." } }));
  assert.deepEqual([again.kind, again.warn], ["download", "The connection kept dropping."]);
});

test("setup: a download under way shows percent and speed, a drop, and a clean-up", () => {
  const pull = (o: object) => setupStep(first({ ollama: "answering", recommend: QWEN, pull: { model: QWEN.model, ...o } }));
  assert.deepEqual(pull({ status: "pulling 6f96", percent: 42, mbps: 12.3 }),
    { kind: "pulling", working: true, warn: "", line: `Downloading ${QWEN.model}. 42% · 12.3 MB a second` });
  assert.equal(pull({ status: "starting", percent: -1 }).line, `Downloading ${QWEN.model}.`);
  assert.match(pull({ status: "waiting", percent: 42 }).line, /connection dropped/);
  assert.match(pull({ status: "cleaning", percent: -1 }).line, /damaged/);
  assert.equal(pull({ status: "success", percent: 100 }).kind, "none");
});

test("setup: the shorter-memory line is a field the panel shows once the model is ready", () => {
  const r = first({ ok: true, short_memory: true });
  assert.equal(r.short_memory, true);
  assert.equal(setupStep(r).kind, "none"); // no button: it's a note, not a step
});

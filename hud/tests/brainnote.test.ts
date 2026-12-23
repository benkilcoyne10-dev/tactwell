import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { brainFallbackNote, localOnly } from "../src/brainnote.ts";

test("fallback note matches what happens, keyed on fallback state and both choices", () => {
  assert.match(brainFallbackNote({ mode: "local", claude_fallback: false }), /never pays Claude/);
  assert.match(brainFallbackNote({ mode: "local", claude_fallback: true }), /paid Claude call/);
  assert.doesNotMatch(brainFallbackNote({ mode: "claude", background: "claude" }), /other does/);
  assert.match(brainFallbackNote({ mode: "claude", background: "claude" }), /the local model does/);
  assert.equal(localOnly({ mode: "claude", background: "local" }), true);
  assert.equal(localOnly({ mode: "local", claude_fallback: true }), false);
});

test("conversation Claude, background Local, fallback off: the limit is for Local-routed turns, not for chat", () => {
  const note = brainFallbackNote({ mode: "claude", background: "local", claude_fallback: false });
  assert.match(note, /background and scheduled work/);
  assert.match(note, /Local-routed turns only/);
  assert.match(note, /chat that you send to Claude still uses Claude/);
  assert.match(note, /never pays Claude on its own/);
});

test("conversation Local says the limit covers chat; fallback on names its scope", () => {
  assert.doesNotMatch(brainFallbackNote({ mode: "local", background: "claude", claude_fallback: false }), /still uses Claude/);
  assert.match(brainFallbackNote({ mode: "claude", background: "local", claude_fallback: true }), /for background and scheduled work/);
  assert.match(brainFallbackNote({ mode: "claude", background: "local", claude_fallback: true }), /paid Claude call/);
});

test("an eval result counts only for the model it graded", async () => {
  const { evalIsFor } = await import("../src/brainnote.ts");
  assert.equal(evalIsFor("model-a", "model-b"), false);
  assert.equal(evalIsFor("demo-local", "demo-local-preview"), false);
  assert.equal(evalIsFor("basil", "basil:latest"), true);
  assert.equal(evalIsFor("model-b", undefined), false);
  const src = (await import("node:fs")).readFileSync(new URL("../src/components/BrainChoice.tsx", import.meta.url), "utf8");
  assert.match(src, /evalIsFor\(l\.model, model\)/);
  assert.match(src, /l\?\.ready && !other \? "text-glow"/);
  assert.match(src, /disabled=\{m === "local" && !localReady && current !== "local"\}/); // unready: unpicked Local is off
});

test("the Settings panel never promises that Claude covers for a local model that isn't ready", () => {
  const panel = readFileSync(new URL("../src/components/BrainChoice.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(panel, /Claude (answers|covers|will answer)[^"`]*until/i);
});

test("what is wrong with the PC's own model is shown as it came, never as a Claude or internet problem", async () => {
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("../src/useBasil.ts", import.meta.url), "utf8");
  assert.match(src, /const friendly = d\.plain \? why[^\n]*\n\s*: \/RateLimit/);
});

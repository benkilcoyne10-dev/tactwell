import { test } from "node:test";
import assert from "node:assert/strict";
import { HOLD_AFTER_MS, enqueue, outboxLine, split, unreachableWhy, without } from "../src/outbox.ts";

test("queue keeps order, skips blanks and caps its size", () => {
  let box = enqueue([], "  turn on the porch light ", 1000, "a");
  box = enqueue(box, "   ", 2000);
  box = enqueue(box, "remind me to call the clerk", 3000, "b");
  assert.deepEqual(box.map((b) => [b.id, b.text]), [["a", "turn on the porch light"], ["b", "remind me to call the clerk"]]);
  let big: ReturnType<typeof enqueue> = [];
  for (let i = 0; i < 40; i++) big = enqueue(big, `m${i}`, i);
  assert.equal(big.length, 30);
  assert.equal(big[0].text, "m0"); // the 31st is refused: an older one is never dropped for it
  assert.equal(enqueue(big, "one more", 99), big);
});

test("fresh messages send oldest first; stale ones are held for a tap", () => {
  const now = 10 * HOLD_AFTER_MS;
  const box = [
    { id: "new", text: "new", ts: now - 60_000 },
    { id: "old", text: "lights off", ts: now - HOLD_AFTER_MS - 1 },
    { id: "mid", text: "mid", ts: now - 30 * 60_000 },
  ];
  const { send, held } = split(box, now);
  assert.deepEqual(send.map((b) => b.id), ["mid", "new"]);
  assert.deepEqual(held.map((b) => b.id), ["old"]);
  assert.deepEqual(without(box, ["new", "mid"]).map((b) => b.id), ["old"]);
});

test("banner line says what's waiting", () => {
  assert.equal(outboxLine(false, 0, 0), "Can't reach Tactwell right now (is Tailscale on?) · anything you send waits here");
  assert.equal(outboxLine(false, 2, 0), "Can't reach Tactwell right now (is Tailscale on?) · 2 messages will send when it's back");
  assert.equal(outboxLine(true, 0, 1), "1 older one held for you");
  assert.equal(outboxLine(true, 0, 0), "");
});

test("the banner says why Basil can't be reached, as best the phone can tell", () => {
  const now = new Date(2026, 10, 27, 15, 0).getTime();
  assert.equal(unreachableWhy(false, now - 60_000, now), "This phone is offline");
  const away = unreachableWhy(true, new Date(2026, 10, 27, 14, 14).getTime(), now);
  assert.match(away, /^Your PC looks off or asleep since 2:14\s?PM\./);
  assert.match(away, /turn on Tailscale on this phone$/);
  assert.equal(unreachableWhy(true, null, now).startsWith("Your PC looks off or asleep. "), true);
  assert.match(outboxLine(false, 0, 0, "This phone is offline"), /^This phone is offline · anything you send waits here$/);
});

test("a shared picture stays attached until it has arrived", async () => {
  const { readFileSync } = await import("node:fs");
  const read = (f: string) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");
  assert.match(read("useBasil.ts"), /const sendImages = [^\n]*Promise<boolean>/);
  const console_ = read("components/Console.tsx");
  assert.match(console_, /if \(shipping\) return;/);
  assert.match(console_, /if \(!ok\) return;/);
});

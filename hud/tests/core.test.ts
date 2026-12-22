import { test } from "node:test";
import assert from "node:assert/strict";
import { AREAS, areaOf, areasInFlight, ball, globe, headline, inked, mind, portrait, withRing, workLine } from "../src/core/shapes.ts";
import { sentenceAt } from "../src/spoken.ts";

test("an answer's one figure stands in the middle; none or several stay words", () => {
  const cases: [string, string][] = [
    ["It's 41 degrees and clear.", "41°"], ["Your train leaves at 6:30 AM.", "6:30"], ["That comes to $299.", "$299"],
    ["Be there by 7 pm.", "7 PM"], ["The battery is at 80 percent.", "80%"], ["About 25 minutes.", "25 min"],
    ["That's 3 days away.", "3 days"], ["It's 1 day away.", "1 day"], ["It's -4° out.", "-4°"],
    ["From 6:30 to 2:00.", ""], ["It's 41 degrees at 6:30.", ""], ["Done.", ""], ["You have 3 emails.", ""], ["", ""],
  ];
  for (const [said, want] of cases) assert.equal(headline(said), want, said);
});

test("a tool lights the part of the mind it belongs to, until it's done", () => {
  assert.equal(areaOf("calendar_events"), "calendar");
  assert.equal(areaOf("set_light"), "house");
  assert.equal(areaOf("spotify_now"), "music");
  assert.equal(areaOf("read_inbox"), "mail");
  assert.equal(areaOf("local_weather"), "world");
  const call = (id: string, name: string, ts: number) => ({ topic: "brain.tool_call", ts, data: { id, name } });
  const events = [call("c", "set_light", 99), { topic: "brain.tool_end", ts: 98, data: { id: "b" } }, call("b", "spotify_now", 97), call("a", "calendar_events", 96)];
  assert.deepEqual(areasInFlight(events, 100), ["house", "calendar"]);
  assert.equal(workLine(["house"]), "Working on the house");
  assert.equal(workLine([]), "");
  assert.deepEqual(areasInFlight(events, 500), []); // a call that never ended doesn't stay lit
});

test("every shape is finite, fits its size, and its first part is still the whole of it", () => {
  const n = 6000, R = 200;
  for (const [name, p, reach] of [["ball", ball(n, R), 1.05], ["globe", globe(n, R), 1.1], ["mind", mind(n, R, ball(n, R * 0.3)), 1.3], ["voice", withRing(ball(n, R), R), 1.7]] as const) {
    let far = 0, left = 0;
    for (let i = 0; i < n; i++) {
      const [x, y, z, tag] = p.subarray(i * 4, i * 4 + 4);
      assert.ok([x, y, z, tag].every(Number.isFinite), name);
      assert.ok(tag >= 0 && tag < 2 + AREAS.length, name);
      far = Math.max(far, Math.hypot(x, y, z));
      if (i < n / 3 && x < 0) left++;
    }
    assert.ok(far <= R * reach && far > R * 0.7, `${name} reaches ${Math.round(far)}`);
    assert.ok(Math.abs(left / (n / 3) - 0.5) < 0.12, `${name}'s first third is lopsided`);
  }
});

/** A 40 x 40 drawing from a colour (or none) per pixel. */
const drawing = (at: (x: number, y: number) => [number, number, number] | null) => {
  const data = new Uint8ClampedArray(40 * 40 * 4);
  for (let y = 0; y < 40; y++) for (let x = 0; x < 40; x++) { const c = at(x, y); if (c) data.set([...c, 255], (y * 40 + x) * 4); }
  return { data, width: 40, height: 40 };
};
const share = (p: Float32Array, inside: (x: number, y: number) => boolean) => {
  let hits = 0;
  for (let i = 0; i < p.length; i += 4) if (inside(p[i], p[i + 1])) hits++;
  return hits / (p.length / 4);
};

test("the core takes the shape of the picked avatar, not of its badge", () => {
  const n = 4000, R = 100, left = (x: number) => x <= 0.01;
  const bare = portrait(n, drawing((x) => (x < 20 ? [240, 240, 240] : null)), R)!;
  assert.equal(share(bare, left), 1);
  const badge = portrait(n, drawing((x, y) => (Math.hypot(x - 19.5, y - 19.5) > 20 ? null : x < 20 && y > 8 && y < 32 ? [230, 220, 90] : [40, 34, 70])), R)!;
  assert.ok(share(badge, left) > 0.9, "the figure on the badge holds nearly every point");
  assert.ok(badge.every(Number.isFinite));
  assert.equal(portrait(n, drawing(() => null), R), null);
});

test("letters become points only where there is ink", () => {
  const data = new Uint8ClampedArray(4 * 4 * 4);
  data[(1 * 4 + 2) * 4 + 3] = 255; // one inked pixel at column 2, row 1
  const p = inked(50, { data, width: 4, height: 4 }, 100, 200, 0.5)!;
  for (let i = 0; i < 50; i++) {
    assert.ok(p[i * 4] >= 101 && p[i * 4] <= 101.5);
    assert.ok(p[i * 4 + 1] >= 200.5 && p[i * 4 + 1] <= 201);
  }
  assert.equal(inked(50, { data: new Uint8ClampedArray(64), width: 4, height: 4 }, 0, 0, 1), null);
});

test("the desk speaker's reply is read along, a sentence at a time", () => {
  const text = "It's 41.5 degrees out. Take the warm coat! You leave at 7.";
  assert.equal(sentenceAt(text, 0), "It's 41.5 degrees out.");
  assert.equal(sentenceAt(text, 2), "Take the warm coat!");
  assert.equal(sentenceAt(text, 60), "You leave at 7.");
  assert.equal(sentenceAt("", 1), "");
});

import { test, mock } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { houseDownWhy, linkCheck } from "../src/linkcheck.ts";

const setup = () => {
  const log = { sent: [] as string[], dead: 0, arrived: [] as string[] };
  const link = linkCheck((d) => log.sent.push(d), () => log.dead++, (ids) => log.arrived.push(...ids), 100);
  return { log, link };
};

test("a pong confirms only what was written before its ping", (t) => {
  mock.timers.enable({ apis: ["setTimeout"] });
  t.after(() => mock.timers.reset());
  const { log, link } = setup();
  link.ping(["a"]);
  link.ping(["b"]);
  assert.deepEqual(log.sent, ['{"type":"ping"}', '{"type":"ping"}']);
  link.heard("event");
  assert.deepEqual(log.arrived, []);
  link.heard("pong");
  assert.deepEqual(log.arrived, ["a"]);
  link.heard("pong");
  assert.deepEqual(log.arrived, ["a", "b"]);
  mock.timers.tick(1000);
  assert.equal(log.dead, 0);
});

test("silence after a ping means the link is dead, and nothing is confirmed", (t) => {
  mock.timers.enable({ apis: ["setTimeout"] });
  t.after(() => mock.timers.reset());
  const { log, link } = setup();
  link.ping(["a"]);
  mock.timers.tick(60);
  link.ping(); // does not push the first deadline back
  mock.timers.tick(40);
  assert.equal(log.dead, 1);
  assert.deepEqual(log.arrived, []);
});

test("a stopped link never fires", (t) => {
  mock.timers.enable({ apis: ["setTimeout"] });
  t.after(() => mock.timers.reset());
  const { log, link } = setup();
  link.ping(["a"]);
  link.stop();
  mock.timers.tick(1000);
  assert.equal(log.dead, 0);
});

test("the screen keeps a typed message until it is confirmed", () => {
  const code = readFileSync(new URL("../src/useBasil.ts", import.meta.url), "utf8");
  assert.match(code, /linkRef\.current\?\.heard\(data\.type\)/);
  assert.match(code, /setInterval\([^;]*PING_EVERY_MS\)/);
  // every chat write goes through post(), which leaves the outbox alone until the pong
  assert.equal(code.match(/type: "chat"/g)?.length, 1);
  assert.match(code, /linkRef\.current\.ping\(items\.map/);
});

test("a live house that dropped says why; a house not set up yet doesn't", () => {
  assert.equal(houseDownWhy("The house can't be reached: Home Assistant isn't answering. There are no live "
    + "readings for lights, so say that plainly."), "Home Assistant isn't answering.");
  assert.equal(houseDownWhy("The house can't be reached: the device map (ha.json) doesn't exist yet. There are no live readings."),
    "The device map (ha.json) doesn't exist yet.");
  assert.equal(houseDownWhy("The house isn't connected to Basil yet."), null);
  assert.equal(houseDownWhy(undefined), null);
  const code = readFileSync(new URL("../src/components/Floorplan.tsx", import.meta.url), "utf8");
  assert.match(code, /house\?\.connected === false \? houseDownWhy\(house\.note\) : null/);
  assert.match(code, /Can't reach the house/);
});

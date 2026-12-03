import { test } from "node:test";
import assert from "node:assert/strict";
import { heartbeatBody, ownBuild, shouldReload } from "../src/heartbeat.ts";

test("own build id from the entry script tag", () => {
  assert.equal(ownBuild([{ src: "http://tablet:8765/assets/index-Byaeu8tJ.js", type: "module" }]), "index-Byaeu8tJ.js");
  assert.equal(ownBuild([{ src: "/src/main.tsx", type: "module" }]), ""); // dev server: never reloads
  assert.equal(ownBuild([{ src: "/assets/HomePage-x1.js", type: "module" }, { src: "/assets/index-A.js?v=2", type: "module" }]), "index-A.js");
});

test("reload only for a new build, on Ambient, with nothing going on", () => {
  assert.equal(shouldReload("index-A.js", "index-B.js", true, false), true);
  assert.equal(shouldReload("index-A.js", "index-A.js", true, false), false);
  assert.equal(shouldReload("index-A.js", "index-B.js", false, false), false); // The user's using a page
  assert.equal(shouldReload("index-A.js", "index-B.js", true, true), false); // talking or a confirmation open
  assert.equal(shouldReload("", "index-B.js", true, false), false);
  assert.equal(shouldReload("index-A.js", "", true, false), false); // server has no build
});

test("battery and charging when the browser has them", async () => {
  const nav = { getBattery: async () => ({ level: 0.137, charging: false }) };
  assert.deepEqual(await heartbeatBody("upstairs", nav), { station: "upstairs", battery: 0.14, charging: false });
});

test("just the station when there's no Battery API or it refuses", async () => {
  assert.deepEqual(await heartbeatBody("kitchen", {}), { station: "kitchen" });
  const refuses = { getBattery: async () => { throw new Error("NotAllowedError"); } };
  assert.deepEqual(await heartbeatBody("kitchen", refuses), { station: "kitchen" });
});

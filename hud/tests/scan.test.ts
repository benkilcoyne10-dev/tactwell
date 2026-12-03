import { test } from "node:test";
import assert from "node:assert/strict";
import { frameSize } from "../src/scan.ts";

test("scan: frames shrink to 2000 px on the long side, never grow", () => {
  assert.deepEqual(frameSize(4000, 3000), { w: 2000, h: 1500 });
  assert.deepEqual(frameSize(1280, 720), { w: 1280, h: 720 });
  assert.deepEqual(frameSize(0, 0), { w: 0, h: 0 });
});

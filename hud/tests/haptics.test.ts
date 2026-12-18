import { test } from "node:test";
import assert from "node:assert/strict";
import { isKeyTap } from "../src/haptics.ts";

test("haptics: only an enabled key control buzzes", () => {
  const inside = (hit: object | null) => ({ closest: () => hit });
  assert.equal(isKeyTap(inside({ disabled: false })), true);
  assert.equal(isKeyTap(inside({ disabled: true })), false);
  assert.equal(isKeyTap(inside(null)), false);
  assert.equal(isKeyTap(null), false);
});

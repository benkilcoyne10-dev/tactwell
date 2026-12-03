import assert from "node:assert/strict";
import { test } from "node:test";
import { guestFace } from "../src/guest.ts";

test("guest mode curtains shared screens and leaves the phone a chip", () => {
  assert.equal(guestFace(false, "upstairs", 1280), "off");
  assert.equal(guestFace(true, "upstairs", 400), "curtain"); // a wall tablet, whatever its width
  assert.equal(guestFace(true, "", 1440), "curtain");
  assert.equal(guestFace(true, "", 390), "chip");
});

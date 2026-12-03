import { test } from "node:test";
import assert from "node:assert/strict";
import { reelSlide } from "../src/reel.ts";

test("reel: the number is the headline, the comparison the footnote", () => {
  assert.deepEqual(reelSlide("7.2 hours of sleep, 0.4 above your usual"),
    { big: "7.2", label: "hours of sleep", foot: "0.4 above your usual" });
  assert.deepEqual(reelSlide("12,480 steps, 1,240 above your usual"),
    { big: "12,480", label: "steps", foot: "1,240 above your usual" });
  assert.deepEqual(reelSlide("HRV 52 ms"), { big: "HRV 52 ms", label: "", foot: "" });
  assert.deepEqual(reelSlide("strength, 45 minutes"), { big: "strength", label: "", foot: "45 minutes" });
});

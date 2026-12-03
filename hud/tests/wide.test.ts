import { test } from "node:test";
import assert from "node:assert/strict";
import { WIDE_MIN, WIDE_QUERY, sidePage, wideColumns } from "../src/wide.ts";

test("wide: switches above any laptop, below a 3440 ultrawide", () => {
  // Tactwell (Dec 2): a 1920 desktop is wide; a 1600 laptop is not
  assert.ok(WIDE_MIN > 1680 && WIDE_MIN <= 1920 && WIDE_MIN < 2560);
  assert.equal(WIDE_QUERY, "(min-width: 1900px)");
});

test("wide: the side column never repeats the page in the middle", () => {
  assert.equal(sidePage("Today"), "Home");
  for (const t of ["Home", "Tasks", "Missions", "Basil", "Health"]) assert.equal(sidePage(t), "Today");
});

test("wide: three columns with the chat open, the page in the middle", () => {
  const three = wideColumns(true).match(/\[(.*)\]/)![1].split("_");
  assert.equal(three.length, 3);
  assert.equal(three[1], "minmax(0,1.5fr)"); // the page is the flexible middle column
  assert.equal(wideColumns(false).match(/\[(.*)\]/)![1].split("_").length, 2);
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { buildIdea, tryIdea } from "../src/scout.ts";

test("try this: asks for the plan as a note, by number only", () => {
  const said = tryIdea(5, 2);
  assert.match(said, /^On task 5, the GitHub scout list: try idea 2\. Write the plan to a note under projects\//);
  assert.match(said, /Install nothing and change nothing else\.$/);
});

test("build it: names Claude Code and asks for the read-back first", () => {
  const said = buildIdea(5, 2);
  assert.match(said, /ask Claude Code to make idea 2, from its plan note if there is one\./);
  assert.match(said, /Read the request back to me first\.$/);
});

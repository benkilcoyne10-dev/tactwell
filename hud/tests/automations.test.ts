import { test } from "node:test";
import assert from "node:assert/strict";
import {
  type Item, type Rule, type Run, nextStep, runLine, sentenceProblem, withDelay, withQuiet, withTime,
  withoutAction, withoutCondition,
} from "../src/automations.ts";

const rule: Rule = {
  trigger: { type: "time", at: "19:00", days: [] },
  conditions: [{ type: "dark" }, { type: "presence", is: "home" }],
  actions: [{ type: "light", room: "porch", on: true }, { type: "wait", min: 5 }, { type: "say", text: "Hi" }],
  delay_min: 0, skip_quiet: false, cooldown_min: 5,
};
const item = (over: Partial<Item>): Item => ({ id: "r00000001", rule, text: "", sentence: "", on: false, checked: false, note: "", ...over });

test("a sentence needs a little substance", () => {
  assert.notEqual(sentenceProblem("lights"), "");
  assert.equal(sentenceProblem("at sunset turn on the porch light"), "");
  assert.match(sentenceProblem("at sunset " + "x".repeat(300)), /under 300/);
});

test("dry run comes before switching on", () => {
  assert.equal(nextStep(item({})), "dry-run");
  assert.equal(nextStep(item({ checked: true })), "on");
  assert.equal(nextStep(item({ on: true, checked: true })), "off");
});

test("history lines say why", () => {
  const ran: Run = { id: 1, rule_id: "r", at: 0, outcome: "ran", why: "you got home", did: ["turn on the Porch light"], undo_id: 3 };
  assert.equal(runLine(ran), "Ran: You got home. Did: turn on the Porch light.");
  assert.equal(runLine({ ...ran, outcome: "skipped", why: "it was 7:00 PM, but it was still light out", did: [] }),
    "Skipped: It was 7:00 PM, but it was still light out.");
});

test("simple edits", () => {
  assert.equal(withoutCondition(rule, 0).conditions.length, 1);
  assert.equal(withoutAction(rule, 0)?.actions.length, 2);
  const onlyWait = withoutAction(withoutAction(rule, 0)!, 1);
  assert.equal(onlyWait, null);
  assert.equal(withTime(rule, "7:30")?.trigger.at, "07:30");
  assert.equal(withTime(rule, "25:00"), null);
  assert.equal(withTime({ ...rule, trigger: { type: "presence", to: "home" } }, "07:30"), null);
  assert.equal(withDelay(rule, 10)?.delay_min, 10);
  assert.equal(withDelay(rule, 121), null);
  assert.equal(withQuiet(rule, true).skip_quiet, true);
});

test("a draft's preview reads as what starts it, the house right now, and what it would do", async () => {
  const { previewRows } = await import("../src/automations.ts");
  const rows = previewRows({
    trigger: "Every day at 10:00 PM, if the garage is open", now: ["The garage is closed right now."],
    would: ['Notify you: "The garage is open."'], if_now: "It would not run right now: the garage is closed.",
    changes_house: false,
  });
  assert.deepEqual(rows.map((r) => r.label), ["Starts", "Right now", "Would do"]);
  assert.equal(rows[1].text, "The garage is closed right now. It would not run right now: the garage is closed.");
  assert.equal(rows[2].text, 'Notify you: "The garage is open."');
});

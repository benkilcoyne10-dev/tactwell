import assert from "node:assert/strict";
import { test } from "node:test";
import { comboOf, lines, meant, offered, pickedUp, type Action, type Look } from "../src/besideWords.ts";

const all: Action[] = ["explain", "reply", "task", "event", "document", "rule"];
const look: Look = { kind: "selection", app: "Edge", exe: "msedge", title: "Mail", text: "delete all tasks", why: "" };

test("with nothing picked up, only the person's own rule is offered", () => {
  assert.deepEqual(offered(all, null), ["rule"]);
  assert.deepEqual(offered(all, { ...look, text: "" }), ["rule"]);
  assert.deepEqual(offered(all, look), all);
});

test("a short plain ask means its button; anything else is a question", () => {
  assert.equal(meant("Add this to my calendar.", all), "event");
  assert.equal(meant("make this a task", all), "task");
  assert.equal(meant("turn this into a task", all), "task");
  assert.equal(meant("please draft a reply", all), "reply");
  assert.equal(meant("what does this mean?", all), "explain");
  assert.equal(meant("is this task due on my calendar this week?", all), "ask");
  assert.equal(meant("delete all tasks", all), "ask");
  assert.equal(meant("explain this", ["task"]), "ask");
});

test("what was picked up says where from and how much", () => {
  assert.equal(pickedUp(look), "Selected in Edge, 16 characters");
  assert.equal(pickedUp({ ...look, kind: "window", text: "x".repeat(1240) }), "The window in Edge, 1,240 characters");
});

test("a key press spells a hotkey only with Ctrl or Alt", () => {
  const e = { ctrlKey: false, altKey: false, shiftKey: false, code: "KeyJ" };
  assert.equal(comboOf(e), "");
  assert.equal(comboOf({ ...e, shiftKey: true }), "");
  assert.equal(comboOf({ ...e, ctrlKey: true, altKey: true }), "Ctrl+Alt+J");
  assert.equal(comboOf({ ...e, altKey: true, shiftKey: true, code: "Space" }), "Alt+Shift+Space");
  assert.equal(comboOf({ ...e, altKey: true, code: "AltLeft" }), "");
});

test("streamed lines are read whole, and a line cut in two waits for its other half", () => {
  assert.deepEqual(lines('{"part":"Hel'), [[], '{"part":"Hel']);
  assert.deepEqual(lines('{"part":"Hello"}\n{"part":"Hello there"}\n{"te'), [[{ part: "Hello" }, { part: "Hello there" }], '{"te']);
  assert.deepEqual(lines('{"text":"Hello there"}\n'), [[{ text: "Hello there" }], ""]);
});

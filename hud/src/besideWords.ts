// The hotkey window's words and small decisions, kept apart from React so they can be tested.

/** What was picked up when the hotkey was pressed (basil/companion/look.py). */
export type Look = { kind: "selection" | "window" | "none"; app: string; exe: string; title: string; text: string; why: string };
export type Action = "explain" | "reply" | "task" | "event" | "document" | "rule";
export type Page = {
  name: string; supported: boolean; on: boolean; hotkey: string; working: boolean; problem: string; blocked: string[];
  keeps: string; local: boolean; where: string; actions: Action[];
};
export type TaskDraft = { title: string; due: string };
export type EventDraft = { title: string; start: string; end: string; where: string };

/** basil/companion/rules.py CHAT_WHY: the one reason the person can lift for a single look. */
export const CHAT_WHY = "Chat and mail apps aren't read unless you say so, this once.";

/** Whole JSON lines out of what has arrived so far, and the unfinished rest to keep for the next piece. */
export function lines(buffer: string): [unknown[], string] {
  const parts = buffer.split("\n");
  const rest = parts.pop() ?? "";
  return [parts.filter((p) => p.trim()).map((p) => JSON.parse(p) as unknown), rest];
}

export const LABEL: Record<Action, string> = {
  explain: "Explain", reply: "Draft a reply", task: "Make a task", event: "Add to calendar",
  document: "Read as a document", rule: "House rule",
};

/** The buttons worth showing: what uses the screen needs something picked up. A house rule is the person's own words. */
export const offered = (actions: Action[], look: Look | null): Action[] =>
  actions.filter((a) => a === "rule" || Boolean(look?.text));

/** The button somebody's own typed words mean, when they ask for one about what was picked up. Only a short, plain ask
 *  counts; anything else is a question. The text on the screen is never looked at here. */
export function meant(words: string, actions: Action[]): Action | "ask" {
  const t = words.trim().toLowerCase().replace(/[.!?]+$/, "").replace(/^(please|can you|could you)\s+/, "");
  const hit: Action | "" =
    /^(add|put) (this|it|that) (to|on|in) (my |the )?calendar$/.test(t) ? "event"
    : /^((make|turn|add) (this|it|that) (into |as )?(a |an |to )?(my )?(task|tasks|to-?do|to-?do list)|make a task( from this)?)$/.test(t) ? "task"
    : /^(draft|write) (me )?a reply( to (this|it|that))?$|^reply to (this|it|that)$/.test(t) ? "reply"
    : /^explain( (this|it|that))?$|^what does (this|it|that) mean$/.test(t) ? "explain"
    : "";
  return hit && actions.includes(hit) ? hit : "ask";
}

/** "Selected in Edge, 1,240 characters" */
export function pickedUp(look: Look): string {
  const n = look.text.length;
  const from = look.kind === "selection" ? `Selected in ${look.app || "this app"}` : `The window in ${look.app || "front"}`;
  return `${from}, ${n.toLocaleString("en-US")} ${n === 1 ? "character" : "characters"}`;
}

/** The hotkey a key press spells ("Ctrl+Alt+J"), or "" until a real key joins Ctrl or Alt. */
export function comboOf(e: { ctrlKey: boolean; altKey: boolean; shiftKey: boolean; code: string }): string {
  const key = e.code === "Space" ? "Space" : /^Key([A-Z])$/.exec(e.code)?.[1] ?? /^Digit(\d)$/.exec(e.code)?.[1]
    ?? /^(F\d{1,2}|Insert|Home|End|PageUp|PageDown)$/.exec(e.code)?.[1];
  if (!key || !(e.ctrlKey || e.altKey)) return "";
  return [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", key].filter(Boolean).join("+");
}

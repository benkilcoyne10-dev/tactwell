// The House rules card's words and simple edits, kept apart from React so they can be tested.

export type Part = { type: string; [key: string]: unknown };
export type Rule = {
  trigger: Part; conditions: Part[]; actions: Part[];
  delay_min: number; skip_quiet: boolean; cooldown_min: number;
};
/** A draft's preview: what starts it, what the house says right now (read, never changed), what it would do. */
export type Preview = { trigger: string; now: string[]; would: string[]; if_now: string; changes_house: boolean };
export type Item = {
  id: string; rule: Rule; text: string; sentence: string; on: boolean; checked: boolean; note: string;
  preview?: Preview | null;
};

/** The preview as three labelled lines, in the order the card shows them. */
export function previewRows(p: Preview): { label: string; text: string }[] {
  return [
    { label: "Starts", text: p.trigger },
    { label: "Right now", text: [...p.now, p.if_now].join(" ") },
    { label: "Would do", text: p.would.join(", then ") },
  ];
}
export type Run = {
  id: number; rule_id: string; at: number; outcome: "ran" | "skipped" | "failed" | "paused" | "refused";
  why: string; did: string[]; undo_id: number | null;
};
export type DryRow = { at: string; ran: boolean; why: string };
export type Dry = { summary: string; ran: number; skipped: number; days: number; note: string; rows: DryRow[]; would_do: string[] };

export const SENTENCE_MAX = 300;

/** What to say about a typed sentence before it is sent. Empty means fine to send. */
export function sentenceProblem(raw: string): string {
  const t = raw.trim();
  if (t.split(/\s+/).length < 3) return "Say when it should happen and what to do, like \"at sunset turn on the porch light\".";
  if (t.length > SENTENCE_MAX) return `Keep it under ${SENTENCE_MAX} characters.`;
  return "";
}

/** The button the user may press next, in order: dry run first, then switch on. */
export function nextStep(item: Item): "dry-run" | "on" | "off" {
  if (item.on) return "off";
  return item.checked ? "on" : "dry-run";
}

const WORDS: Record<Run["outcome"], string> = {
  ran: "Ran", skipped: "Skipped", failed: "Stopped", paused: "Switched off", refused: "Refused",
};

/** One history line: "Ran: you got home. Turned on the Hallway light." */
export function runLine(run: Run): string {
  const why = run.why ? run.why[0].toUpperCase() + run.why.slice(1) : "";
  const did = run.outcome === "ran" && run.did.length ? ` Did: ${run.did.join(", ")}.` : "";
  return `${WORDS[run.outcome] ?? run.outcome}: ${why}.${did}`.replace(/\.\./g, ".");
}

export function when(seconds: number, now: Date = new Date()): string {
  const d = new Date(seconds * 1000);
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const sameDay = d.toDateString() === now.toDateString();
  return sameDay ? time : `${d.toLocaleDateString([], { weekday: "short" })} ${time}`;
}

const realActions = (r: Rule) => r.actions.filter((a) => a.type !== "wait").length;

/** The rule without one condition. */
export function withoutCondition(rule: Rule, index: number): Rule {
  return { ...rule, conditions: rule.conditions.filter((_, i) => i !== index) };
}

/** The rule without one action, or null when it would be left doing nothing. */
export function withoutAction(rule: Rule, index: number): Rule | null {
  const next = { ...rule, actions: rule.actions.filter((_, i) => i !== index) };
  return realActions(next) ? next : null;
}

const HM = /^([01]?\d|2[0-3]):([0-5]\d)$/;

/** A new time for a time trigger ("19:30"), or null when the rule isn't started by a time or the time is wrong. */
export function withTime(rule: Rule, hm: string): Rule | null {
  const m = HM.exec(hm.trim());
  if (rule.trigger.type !== "time" || !m) return null;
  return { ...rule, trigger: { ...rule.trigger, at: `${m[1].padStart(2, "0")}:${m[2]}` } };
}

/** A new delay in minutes (0 to 120). */
export function withDelay(rule: Rule, minutes: number): Rule | null {
  if (!Number.isInteger(minutes) || minutes < 0 || minutes > 120) return null;
  return { ...rule, delay_min: minutes };
}

export function withQuiet(rule: Rule, skip: boolean): Rule {
  return { ...rule, skip_quiet: skip };
}

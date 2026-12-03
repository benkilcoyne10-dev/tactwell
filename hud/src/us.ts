// Pure helpers for the Us section (HUD 2.0): moments grouped and clamped, people as identity tiles.

export type Moment = { date: string; text: string; source: string };
export type MomentRow = { date: string; text: string; source: string; count: number };

const PR = /^New personal record:\s*(.+?)\.?$/;

/** Newest first; personal records on the same day fold into one row ("5 personal records · rows 140×10 +4"). */
export function groupMoments(moments: Moment[] | undefined): MomentRow[] {
  const out: MomentRow[] = [];
  const prs = new Map<string, { row: MomentRow; first: string }>();
  for (const m of [...(moments ?? [])].reverse()) {
    const pr = PR.exec(m.text);
    if (!pr) { out.push({ ...m, count: 1 }); continue; }
    const hit = prs.get(m.date);
    if (!hit) {
      const row = { ...m, count: 1 };
      prs.set(m.date, { row, first: pr[1] });
      out.push(row);
      continue;
    }
    hit.row.count += 1;
    hit.row.text = `${hit.row.count} personal records · ${hit.first} +${hit.row.count - 1}`;
  }
  return out;
}

/** The first n rows plus how many are behind "More". */
export function clamp<T>(rows: T[], n: number, open: boolean): { shown: T[]; hidden: number } {
  if (open || rows.length <= n) return { shown: rows, hidden: 0 };
  return { shown: rows.slice(0, n), hidden: rows.length - n };
}

/** Up to two initials for a person's tile. */
export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return (parts.length === 1 ? parts[0].slice(0, 2) : parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

/** Identity hue by relationship, so a glance tells family from partner from friends. */
export function relationHue(relation: string): string {
  const r = relation.toLowerCase();
  if (/girlfriend|boyfriend|partner|wife|husband|fianc/.test(r)) return "#e59ac0";
  if (/mom|mother|dad|father|sister|brother|aunt|uncle|grand|cousin|family/.test(r)) return "#e8c26a";
  if (/friend|buddy|roommate/.test(r)) return "#7dd3c0";
  if (/boss|coworker|colleague|work|manager|client/.test(r)) return "#7fb0ec";
  return "#9aa4b2";
}

/** "What I learned today" as count chips instead of a run-on sentence: rules first, then everything else. */
export function learnedChips(items: { kind: string }[] | undefined): string[] {
  const list = items ?? [];
  const rules = list.filter((m) => m.kind === "rule").length;
  const facts = list.length - rules;
  return [
    rules ? `${rules} rule${rules === 1 ? "" : "s"}` : "",
    facts ? `${facts} thing${facts === 1 ? "" : "s"} about you` : "",
  ].filter(Boolean);
}

/** Whether any person still lacks a birthday and gift ideas: the filing hint shows only then, and once. */
export function needsHint(people: { birthday: string; gifts: unknown[] }[] | undefined): boolean {
  const list = people ?? [];
  return !list.length || list.some((p) => !p.birthday && !p.gifts.length);
}

/** For a form's setter after a save worked: empty the box only if it still holds what was sent. A failed save,
 *  or words typed while it ran, stay. */
export const clearSaved = (sent: string) => (now: string) => (now === sent ? "" : now);

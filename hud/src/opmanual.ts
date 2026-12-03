// Basil → How I work: the operating manual (basil/cos/opmanual.py, GET /api/opmanual) as cards of short lines.

export type Section = { key: string; title: string; said: { id: string; text: string; day: string }[]; observed: string[] };
export type Line = { id: string; text: string; why: string; said: boolean };

// What lifts him and what drains him lead; the rest follow.
const ORDER = ["helps", "drains", "energy", "stuck", "rules"];
const TITLES: Record<string, string> = { helps: "▲ What lifts me", drains: "▼ What drains me" };
export const HINTS: Record<string, string> = {
  helps: "music on for admin work", drains: "back-to-back calls", energy: "I'm sharpest before noon",
  stuck: "a walk gets me unstuck", rules: "no meetings before 9",
};
export const MAX_SHOWN = 5;

/** One card per section: The user's own lines newest first, then what the data shows. Every line says where it came from. */
export function cards(sections: Section[]) {
  return ORDER.flatMap((key) => {
    const s = sections.find((x) => x.key === key);
    if (!s) return [];
    const lines: Line[] = [
      ...[...s.said].reverse().map((e) => ({ id: e.id, text: e.text, why: `You said this on ${day(e.day)}.`, said: true })),
      ...s.observed.map((text, i) => ({ id: `seen-${key}-${i}`, text, why: "From your own focus history on this PC.", said: false })),
    ];
    return [{ key, title: TITLES[key] ?? s.title, lines }];
  });
}

export function day(iso: string): string {
  const d = new Date(`${iso}T12:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

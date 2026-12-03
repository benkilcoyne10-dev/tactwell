import { CHAT_LABEL } from "./brand.ts";
/** The morning debrief: the night's overnight work told in a few slides and one short spoken line, in
 * Basil's voice. Pure (no React, no imports), so the node tests can load it directly. */

/** `about` is the night's first description of the item (a later slice's summary only covers what was left). */
export type DebriefItem = { at: string; name: string; id: string; result: "shipped" | "partial"; summary: string; try: string;
  about?: string; demo?: string };
export type DebriefWaiting = { name: string; id: string };
export type Slide =
  | { kind: "intro"; title: string; body: string }
  | { kind: "item"; title: string; body: string; tab: string; partial: boolean; n: number; of: number; id: string; demo: string }
  | { kind: "waiting"; title: string; body: string; names: string[] }
  | { kind: "outro"; title: string; body: string };

/** How many of the night's items get a slide of their own. The API already puts the user's stars first. */
export const DEBRIEF_TOP = 5;
export const DEBRIEF_EVENT = "basil:debrief";
export const DEBRIEF_SEEN_KEY = "basil.debrief.seen";

const clean = (name: string) => name.replace(/^"|"$/g, "").trim();
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function debriefSlides(items: DebriefItem[], waiting: DebriefWaiting[] = [], top = DEBRIEF_TOP): Slide[] {
  if (!items.length) return [];
  const shipped = items.filter((i) => i.result === "shipped").length;
  const going = items.length - shipped;
  const picks = items.slice(0, top);
  const slides: Slide[] = [{
    kind: "intro",
    title: "While you slept",
    body: `${plural(shipped, "upgrade", "upgrades")} shipped overnight${going ? `, and ${going} more under way` : ""}. `
      + (picks.length === 1 ? "Here's the one you asked for most." : `Here are the ${picks.length} you asked for most.`),
  }];
  picks.forEach((i, n) => slides.push({
    kind: "item", title: clean(i.name), body: i.about || i.summary, tab: i.try || "Today", partial: i.result === "partial",
    n: n + 1, of: picks.length, id: i.id, demo: i.demo ?? "",
  }));
  if (waiting.length) {
    slides.push({
      kind: "waiting", title: `${plural(waiting.length, "thing waits", "things wait")} on you`,
      body: "Each needs hardware, a sign-in or a call from you before a run can build it.",
      names: waiting.map((w) => clean(w.name)),
    });
  }
  const rest = items.length - picks.length;
  slides.push(rest > 0
    ? { kind: "outro", title: `And ${rest} more`, body: `Everything else is in ${CHAT_LABEL} → Roadmap, with what each one does.` }
    : { kind: "outro", title: "That's the night", body: `It's all in ${CHAT_LABEL} → Roadmap too.` });
  return slides;
}

/** What Basil says aloud: a few sentences, never the list of a hundred things. */
export function debriefScript(items: DebriefItem[], waiting: DebriefWaiting[] = [], hour = 8, top = 3): string {
  if (!items.length) return "";
  const shipped = items.filter((i) => i.result === "shipped").length;
  const names = items.slice(0, top).map((i) => clean(i.name).replace(/,/g, ""));  // a comma in a name reads as a list
  const list = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0];
  const hello = hour >= 5 && hour < 12 ? "Good morning." : "Hello.";
  const wait = waiting.length ? ` ${plural(waiting.length, "thing is", "things are")} waiting on you.` : "";
  return `${hello} While you slept I shipped ${plural(shipped, "upgrade", "upgrades")}. `
    + `The ones you asked for first: ${list}.${wait} The rest is in the roadmap.`;
}

/** The night a morning belongs to: the overnight runs start at 9 PM, so anything before noon counts toward
 * the previous evening's date. */
export function nightKey(now: Date): string {
  const d = new Date(now.getTime() - 12 * 3600_000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Open by itself once per night, in the morning, and only when there's something to tell. */
export function shouldAutoOpen(hasItems: boolean, seenNight: string, now: Date): boolean {
  const hour = now.getHours();
  return hasItems && hour >= 5 && hour < 12 && seenNight !== nightKey(now);
}

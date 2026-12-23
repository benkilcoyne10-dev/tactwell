/** Open the brain dump sheet from anywhere (the orb's quick actions, the command palette). The sheet's code
 * loads on the first ask, so this stays out of it. With `text` it opens already sorting that. */
export const openBrainDump = (text = "") => window.dispatchEvent(new CustomEvent("basil:braindump", { detail: text }));

/** A thought caught while an earlier one is sorted but not filed joins it: only filing or Redo clears the sheet. */
export const joinSorted = <T extends { text: string; items: unknown[] }>(old: T | null, now: T): T =>
  old ? { ...now, text: `${old.text}\n${now.text}`, items: [...old.items, ...now.items] } : now;

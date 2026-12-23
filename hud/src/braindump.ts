/** Open the brain dump sheet from anywhere (the orb's quick actions, the command palette). The sheet's code
 * loads on the first ask, so this stays out of it. With `text` it opens already sorting that. */
export const openBrainDump = (text = "") => window.dispatchEvent(new CustomEvent("basil:braindump", { detail: text }));

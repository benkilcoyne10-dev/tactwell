/** The phone keyboard (Tactwell phone round, Dec 2 2026). Pure helpers; usePhoneTyping.ts holds the React side. */

type Focusable = { tagName?: string; isContentEditable?: boolean; type?: string; readOnly?: boolean; disabled?: boolean } | null | undefined;

// input types that bring up the on-screen keyboard
const TYPED = new Set(["", "text", "search", "email", "url", "tel", "password", "number"]);

/** True when focus is somewhere the on-screen keyboard opens for: a text box, a text area or editable text. */
export function isTextEntry(el: Focusable): boolean {
  if (!el) return false;
  if (el.isContentEditable) return true;
  const tag = (el.tagName ?? "").toUpperCase();
  if (el.readOnly || el.disabled) return false;
  if (tag === "TEXTAREA") return true;
  return tag === "INPUT" && TYPED.has((el.type ?? "").toLowerCase());
}

/** The chat is "at the bottom" (so it follows new replies and keyboard changes) within `slack` px of the end. */
export const nearBottom = (scrollTop: number, clientHeight: number, scrollHeight: number, slack = 80): boolean =>
  scrollHeight - (scrollTop + clientHeight) <= slack;

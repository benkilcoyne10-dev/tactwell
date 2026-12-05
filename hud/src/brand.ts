// Public names , in one place: the app, the assistant and the wake word. The public name
// is not cleared as a trademark.

/** PUBLIC_NAME: the app's public name. This is the one place to change it (mirrors basil/brand.py NAME for the HUD). */
export const PUBLIC_NAME = "Tactwell";
/** What this screen last heard the assistant is called and looks like (the PC holds the real choice). */
const CHOSEN = "basil.assistant";
function chosen(): { name?: string; avatar?: string } {
  try { return JSON.parse(localStorage.getItem(CHOSEN) ?? "{}") ?? {}; } catch { return {}; } // no storage: the default
}
/** The assistant's name: the one the user picked, else the product's. Read once when the page loads. */
export const NAME: string = chosen().name || PUBLIC_NAME;
export const AVATAR: string = chosen().avatar || "mark";
/** Keep the PC's answer. True only when it differs from what this page loaded with and could be kept, so a reload
 *  shows it everywhere (and can't loop where there's no storage). */
export function rememberAssistant(name: string, avatar: string): boolean {
  if (name === NAME && avatar === AVATAR) return false;
  try { localStorage.setItem(CHOSEN, JSON.stringify({ name, avatar })); } catch { return false; }
  return true;
}
/** The public label for the chat panel (never the private assistant name). */
export const CHAT_LABEL = "Assistant";
/** The chat panel's quiet line while nothing is happening. */
export const CHAT_TAGLINE = "Your supportive co-pilot";
/** The chat input's resting placeholder. */
export const CHAT_PLACEHOLDER = `Message ${CHAT_LABEL}`;

/** Where "Request a device" on the first screen goes. Empty: the link is not shown. */
export const DEVICE_REQUEST_URL: string = "";

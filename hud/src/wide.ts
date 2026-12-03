// The big curved monitor (the user, Nov 28): a window this wide gets a third column, so the page sits in the middle of the
// curve (the edges are the hardest to read) with the conversation on one side and the rest of the day on the other.

/** The width (CSS px) where the HUD switches to the wide layout: wider than any laptop, narrower than a 3440 ultrawide.
 *  Tactwell (Dec 2): 1900, so a 1920 x 800 desktop gets chat | Today | Home as in the handoff mockup (was 2200). */
export const WIDE_MIN = 1900;
export const WIDE_QUERY = `(min-width: ${WIDE_MIN}px)`;

/** What the side column shows: Today beside any other page, and the house beside Today. */
export function sidePage(tab: string): "Today" | "Home" {
  return tab === "Today" ? "Home" : "Today";
}

/** The main grid's columns on a wide screen: chat | page | side, or page | side with the chat folded away. */
export function wideColumns(chatOpen: boolean): string {
  return chatOpen ? "lg:grid-cols-[minmax(400px,0.62fr)_minmax(0,1.5fr)_minmax(380px,0.62fr)]"
    : "lg:grid-cols-[minmax(0,1.5fr)_minmax(380px,0.6fr)]";
}

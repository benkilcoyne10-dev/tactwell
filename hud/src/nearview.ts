/** Pure helpers for NearView (kept apart so node's test runner can load them without React). */

/** Start mounting a below-the-fold card when it's within this distance of the screen: about one phone
 *  screen ahead, so a normal scroll never meets an empty spot. */
export const NEAR_MARGIN = "900px 0px";

/** Mount at once where lazy mounting can't work (no IntersectionObserver: old browsers, tests). */
export function shouldMountNow(win: { IntersectionObserver?: unknown } | undefined): boolean {
  return !win || typeof win.IntersectionObserver !== "function";
}

/** Feeds the phone opens on from localStorage (the useData allowlist): Today's first screen. */
export const FIRST_SCREEN_FEEDS = ["/api/today", "/api/weather", "/api/overnight", "/api/attention", "/api/trends",
  "/api/pins"] as const;
